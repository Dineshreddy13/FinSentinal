import asyncio
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from time import perf_counter

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.repositories.assistant import AssistantReadRepository
from app.db.session import SessionLocal
from app.integrations.llm import LocalLLMClientProtocol, OllamaClient
from app.integrations.market_data.base import AuthorizedHistoricalPriceProvider
from app.services.agents.contracts import (
    AgentInput,
    AgentName,
    AgentOutput,
    AgentStatus,
    AssistantCapabilitiesResponse,
    AssistantIntent,
    AssistantQueryRequest,
    AssistantQueryResponse,
    EvidenceReference,
    ExecutionMetadata,
    IntentClassificationPlan,
    RegisteredAgentInfo,
    SynthesizedAnswerPayload,
)
from app.services.agents.specialists import (
    EventIntelligenceAgent,
    IntentClassificationAgent,
    PortfolioExposureAgent,
    PortfolioRiskAgent,
    ResearchAgent,
    ResponseSynthesisAgent,
    SentimentAgent,
)
from app.services.portfolio_exposure import PortfolioNotFoundError
from app.services.rag_embeddings import LocalEmbeddingService

_URL_RE = re.compile(r"https?://[^\s\)\]>\"']+")
_PRESCRIPTIVE_ADVICE_RE = re.compile(
    r"\b(?:you\s+should\s+(?:buy|sell|invest|exit)|buy\s+shares\s+now|"
    r"sell\s+shares\s+now|strong\s+buy|strong\s+sell|guaranteed\s+profit)\b",
    re.IGNORECASE,
)

INTENT_TO_AGENTS: dict[AssistantIntent, tuple[AgentName, ...]] = {
    AssistantIntent.FINANCIAL_RESEARCH: (AgentName.RESEARCH,),
    AssistantIntent.EVENT_ANALYSIS: (AgentName.EVENT_INTELLIGENCE,),
    AssistantIntent.SENTIMENT_ANALYSIS: (AgentName.SENTIMENT,),
    AssistantIntent.PORTFOLIO_EXPOSURE: (AgentName.PORTFOLIO_EXPOSURE,),
    AssistantIntent.PORTFOLIO_RISK: (AgentName.PORTFOLIO_RISK,),
    AssistantIntent.UNSUPPORTED_OR_AMBIGUOUS: (),
}


@dataclass(frozen=True, slots=True)
class _SpecialistDescriptor:
    agent_name: AgentName
    role: str
    uses_llm: bool
    persists_data: bool = False


REGISTERED_AGENTS: tuple[_SpecialistDescriptor, ...] = (
    _SpecialistDescriptor(
        agent_name=AgentName.INTENT_CLASSIFICATION,
        role=(
            "Classify natural-language queries into allowlisted financial intents via Ollama JSON"
        ),
        uses_llm=True,
    ),
    _SpecialistDescriptor(
        agent_name=AgentName.RESEARCH,
        role="Retrieve source-grounded passages via hybrid pgvector + PostgreSQL FTS search",
        uses_llm=False,
    ),
    _SpecialistDescriptor(
        agent_name=AgentName.EVENT_INTELLIGENCE,
        role="Read persisted deduplicated financial events, entities, and evidence",
        uses_llm=False,
    ),
    _SpecialistDescriptor(
        agent_name=AgentName.SENTIMENT,
        role="Read persisted FinBERT predictions excluding skipped segments from distributions",
        uses_llm=False,
    ),
    _SpecialistDescriptor(
        agent_name=AgentName.PORTFOLIO_EXPOSURE,
        role="Compute deterministic event-to-portfolio direct and sector exposures",
        uses_llm=False,
    ),
    _SpecialistDescriptor(
        agent_name=AgentName.PORTFOLIO_RISK,
        role=("Compute deterministic portfolio VaR/volatility/Sharpe over authorized prices"),
        uses_llm=False,
    ),
    _SpecialistDescriptor(
        agent_name=AgentName.RESPONSE_SYNTHESIS,
        role="Synthesize evidence-grounded answers strictly from specialist outputs via Ollama",
        uses_llm=True,
    ),
)

_ALLOWLISTED_SPECIALISTS: frozenset[AgentName] = frozenset(
    {
        AgentName.RESEARCH,
        AgentName.EVENT_INTELLIGENCE,
        AgentName.SENTIMENT,
        AgentName.PORTFOLIO_EXPOSURE,
        AgentName.PORTFOLIO_RISK,
    }
)


def select_specialist_agents(plan: IntentClassificationPlan) -> list[AgentName]:
    """Deterministically map intents to an ordered deduplicated allowlist of specialists."""
    if plan.is_ambiguous_or_unsupported or plan.intents == [
        AssistantIntent.UNSUPPORTED_OR_AMBIGUOUS
    ]:
        return []

    selected: list[AgentName] = []
    seen: set[AgentName] = set()
    for intent in plan.intents:
        for agent_name in INTENT_TO_AGENTS.get(intent, ()):
            if agent_name in _ALLOWLISTED_SPECIALISTS and agent_name not in seen:
                seen.add(agent_name)
                selected.append(agent_name)
    return selected


def _validate_synthesis_grounding(
    synthesis: SynthesizedAnswerPayload,
    evidence_catalog: list[EvidenceReference],
    *,
    advice_requested: bool,
) -> tuple[str, bool, list[str]]:
    """Verify cited IDs and URLs exist in specialist outputs and enforce advice boundaries."""
    valid_ids = {ev.evidence_id for ev in evidence_catalog}
    valid_urls = {ev.url.rstrip(".,;") for ev in evidence_catalog if ev.url}
    warnings: list[str] = []
    grounded = True

    invalid_ids = [cid for cid in synthesis.cited_evidence_ids if cid not in valid_ids]
    if invalid_ids:
        grounded = False
        warnings.append(
            f"Stripped unverified evidence citation ID(s) emitted by LLM: {invalid_ids}."
        )

    urls_in_text = {u.rstrip(".,;") for u in _URL_RE.findall(synthesis.answer)}
    unverified_urls = sorted(u for u in urls_in_text if u not in valid_urls)
    if unverified_urls:
        grounded = False
        warnings.append(
            "Response contained unverified URL(s) absent from specialist evidence: "
            f"{unverified_urls}."
        )

    sections = [synthesis.answer.strip()]
    if synthesis.key_facts:
        sections.append(
            "Facts & Persisted Records:\n" + "\n".join(f"- {x}" for x in synthesis.key_facts)
        )
    if synthesis.model_predictions_and_scores:
        sections.append(
            "Model Predictions & Retrieval Scores (Non-Deterministic Confidence):\n"
            + "\n".join(f"- {x}" for x in synthesis.model_predictions_and_scores)
        )
    if synthesis.calculations_summary:
        sections.append(
            "Deterministic Calculations:\n"
            + "\n".join(f"- {x}" for x in synthesis.calculations_summary)
        )
    if synthesis.uncertainty_and_insufficient_evidence:
        sections.append(
            "Uncertainty & Unavailable Data:\n"
            + "\n".join(f"- {x}" for x in synthesis.uncertainty_and_insufficient_evidence)
        )

    final_text = "\n\n".join(sections)

    if advice_requested or _PRESCRIPTIVE_ADVICE_RE.search(final_text):
        disclaimer = (
            "Boundary Notice: FinSentinel is an academic financial research platform and does not "
            "provide personalized buy/sell recommendations or investment advice."
        )
        if "does not provide personalized" not in final_text.lower():
            final_text = f"{disclaimer}\n\n{final_text}"
        warnings.append(disclaimer)

    return final_text, grounded, warnings


class MultiAgentOrchestrator:
    """Central allowlisted multi-agent orchestrator with bounded concurrency & isolation."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        session_factory: Callable[[], Session] | None = None,
        llm_client: LocalLLMClientProtocol | None = None,
        embedding_service: LocalEmbeddingService | None = None,
        authorized_price_provider: AuthorizedHistoricalPriceProvider | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._session_factory = session_factory or SessionLocal
        self._llm = llm_client or OllamaClient(self._settings)
        self._embeddings = embedding_service or LocalEmbeddingService(self._settings)
        self._price_provider = authorized_price_provider
        self._assistant_repo = AssistantReadRepository()

        self._intent_agent = IntentClassificationAgent(self._llm, self._settings)
        self._research_agent = ResearchAgent(self._embeddings, self._settings)
        self._event_agent = EventIntelligenceAgent(self._settings)
        self._sentiment_agent = SentimentAgent(self._settings)
        self._exposure_agent = PortfolioExposureAgent(self._settings)
        self._risk_agent = PortfolioRiskAgent(
            self._settings, authorized_price_provider=self._price_provider
        )
        self._synthesis_agent = ResponseSynthesisAgent(self._llm, self._settings)

    async def inspect_capabilities(self) -> AssistantCapabilitiesResponse:
        """Inspect installed Ollama models (no pulling) and allowlisted agents."""
        availability = await self._llm.inspect_availability()
        notes = [
            (
                "Automatic model downloading/pulling is disabled; only locally installed Ollama "
                "models are used."
            ),
            (
                "Specialists are invoked exclusively through an allowlisted deterministic registry "
                "(no recursion)."
            ),
            (
                "Quantitative Portfolio Risk Engine remains unavailable unless an authorized "
                "historical price provider is configured."
            ),
        ]
        return AssistantCapabilitiesResponse(
            orchestrator_version=self._settings.assistant_orchestrator_version,
            ollama_reachable=availability.reachable,
            ollama_base_url=availability.base_url,
            configured_model=availability.configured_model,
            configured_model_installed=availability.configured_model_installed,
            installed_models=[m.name for m in availability.installed_models],
            ollama_error=availability.error,
            registered_agents=[
                RegisteredAgentInfo(
                    agent_name=d.agent_name,
                    role=d.role,
                    uses_llm=d.uses_llm,
                    persists_data=d.persists_data,
                )
                for d in REGISTERED_AGENTS
            ],
            notes=notes,
        )

    def _validate_portfolio_sync(self, portfolio_id: int) -> None:
        session = self._session_factory()
        try:
            if self._assistant_repo.portfolio_exists(session, portfolio_id) is None:
                raise PortfolioNotFoundError(f"Portfolio id={portfolio_id} not found.")
        finally:
            session.close()

    def _run_sync_agent_isolated(
        self,
        agent_name: AgentName,
        agent_input: AgentInput,
    ) -> AgentOutput:
        session = self._session_factory()
        try:
            if agent_name == AgentName.RESEARCH:
                return self._research_agent.run_sync(session, agent_input)
            if agent_name == AgentName.EVENT_INTELLIGENCE:
                return self._event_agent.run_sync(session, agent_input)
            if agent_name == AgentName.SENTIMENT:
                return self._sentiment_agent.run_sync(session, agent_input)
            if agent_name == AgentName.PORTFOLIO_EXPOSURE:
                return self._exposure_agent.run_sync(session, agent_input)
            raise ValueError(f"Sync dispatch requested for unsupported agent: {agent_name}")
        finally:
            session.close()

    async def _run_async_risk_isolated(self, agent_input: AgentInput) -> AgentOutput:
        session = self._session_factory()
        try:
            return await self._risk_agent.run(session, agent_input)
        finally:
            session.close()

    async def _execute_specialist_with_guard(
        self,
        semaphore: asyncio.Semaphore,
        agent_name: AgentName,
        agent_input: AgentInput,
    ) -> AgentOutput:
        if agent_name not in _ALLOWLISTED_SPECIALISTS:
            now = datetime.now(UTC)
            return AgentOutput(
                agent_name=agent_name,
                status=AgentStatus.FAILED,
                status_reason="non_allowlisted_agent",
                summary=f"Rejected non-allowlisted specialist '{agent_name}'.",
                errors=[f"Agent '{agent_name}' is not in the orchestrator allowlist."],
                metadata=ExecutionMetadata(
                    started_at_utc=now,
                    finished_at_utc=now,
                    duration_ms=0.0,
                    version=self._settings.assistant_orchestrator_version,
                ),
            )

        started_at = datetime.now(UTC)
        t0 = perf_counter()
        async with semaphore:
            try:
                timeout = float(self._settings.assistant_agent_timeout_seconds)
                if agent_name == AgentName.PORTFOLIO_RISK:
                    return await asyncio.wait_for(
                        self._run_async_risk_isolated(agent_input),
                        timeout=timeout,
                    )
                return await asyncio.wait_for(
                    asyncio.to_thread(self._run_sync_agent_isolated, agent_name, agent_input),
                    timeout=timeout,
                )
            except TimeoutError:
                return AgentOutput(
                    agent_name=agent_name,
                    status=AgentStatus.FAILED,
                    status_reason="agent_timeout",
                    summary=(
                        f"Agent '{agent_name.value}' timed out after "
                        f"{self._settings.assistant_agent_timeout_seconds}s."
                    ),
                    errors=[
                        "Execution exceeded timeout "
                        f"({self._settings.assistant_agent_timeout_seconds}s)."
                    ],
                    metadata=ExecutionMetadata(
                        started_at_utc=started_at,
                        finished_at_utc=datetime.now(UTC),
                        duration_ms=round((perf_counter() - t0) * 1000.0, 2),
                        version=self._settings.assistant_orchestrator_version,
                    ),
                )
            except Exception as exc:
                return AgentOutput(
                    agent_name=agent_name,
                    status=AgentStatus.FAILED,
                    status_reason="agent_unhandled_error",
                    summary=f"Agent '{agent_name.value}' failed unexpectedly: {exc}",
                    errors=[f"{type(exc).__name__}: {exc}"],
                    metadata=ExecutionMetadata(
                        started_at_utc=started_at,
                        finished_at_utc=datetime.now(UTC),
                        duration_ms=round((perf_counter() - t0) * 1000.0, 2),
                        version=self._settings.assistant_orchestrator_version,
                    ),
                )

    async def execute_query(self, request: AssistantQueryRequest) -> AssistantQueryResponse:
        """Orchestrate intent classification, bounded specialist execution, and synthesis."""
        trace_id = uuid.uuid4().hex[:16]
        t0 = perf_counter()

        # 1. Validate portfolio identifier against PostgreSQL up front when supplied.
        if request.portfolio_id is not None:
            await asyncio.to_thread(self._validate_portfolio_sync, request.portfolio_id)

        # 2. Classify intent via local Ollama structured output.
        base_input = AgentInput(
            trace_id=trace_id,
            query=request.query,
            portfolio_id=request.portfolio_id,
            context=request.context,
        )
        try:
            intent_output = await asyncio.wait_for(
                self._intent_agent.run(base_input),
                timeout=float(self._settings.ollama_timeout_seconds),
            )
        except TimeoutError:
            now = datetime.now(UTC)
            intent_output = AgentOutput(
                agent_name=AgentName.INTENT_CLASSIFICATION,
                status=AgentStatus.UNAVAILABLE,
                status_reason="intent_classification_timeout",
                summary="Intent classification timed out.",
                errors=["Ollama intent classification timed out."],
                metadata=ExecutionMetadata(
                    started_at_utc=now,
                    finished_at_utc=now,
                    duration_ms=round((perf_counter() - t0) * 1000.0, 2),
                    model_id=self._llm.model_name,
                    version=self._settings.assistant_orchestrator_version,
                ),
            )

        agent_outputs: list[AgentOutput] = [intent_output]
        warnings: list[str] = list(intent_output.warnings)

        if intent_output.status != AgentStatus.SUCCESS:
            statuses = {out.agent_name: out.status for out in agent_outputs}
            return AssistantQueryResponse(
                trace_id=trace_id,
                orchestrator_version=self._settings.assistant_orchestrator_version,
                query=request.query,
                portfolio_id=request.portfolio_id,
                intents=[AssistantIntent.UNSUPPORTED_OR_AMBIGUOUS],
                selected_agents=[AgentName.INTENT_CLASSIFICATION],
                agent_statuses=statuses,
                agent_outputs=agent_outputs,
                final_response=(
                    f"Unable to process query because local Ollama intent classification was "
                    f"{intent_output.status.value}: {intent_output.summary}"
                ),
                response_grounded=True,
                evidence_references=[],
                warnings=warnings,
                limitations=[
                    "Local Ollama intent classification failed; no fallback LLM was used."
                ],
                duration_ms=round((perf_counter() - t0) * 1000.0, 2),
            )

        plan = IntentClassificationPlan.model_validate(intent_output.structured_data["plan"])

        # 3. Handle unsupported / ambiguous requests without dispatching specialist agents.
        if plan.is_ambiguous_or_unsupported or plan.intents == [
            AssistantIntent.UNSUPPORTED_OR_AMBIGUOUS
        ]:
            reason = plan.unsupported_reason or (
                "Request is outside FinSentinel's supported financial research, event, "
                "sentiment, or portfolio scope."
            )
            advice_note = (
                " Personalized buy/sell instructions or investment advice are not supported."
                if plan.investment_advice_requested
                else ""
            )
            statuses = {out.agent_name: out.status for out in agent_outputs}
            return AssistantQueryResponse(
                trace_id=trace_id,
                orchestrator_version=self._settings.assistant_orchestrator_version,
                query=request.query,
                portfolio_id=request.portfolio_id,
                intents=plan.intents,
                selected_agents=[AgentName.INTENT_CLASSIFICATION],
                agent_statuses=statuses,
                agent_outputs=agent_outputs,
                final_response=f"Unsupported or ambiguous request: {reason}{advice_note}",
                response_grounded=True,
                evidence_references=[],
                warnings=warnings,
                limitations=[
                    "No specialists were invoked because the request was out of scope or ambiguous."
                ],
                duration_ms=round((perf_counter() - t0) * 1000.0, 2),
            )

        # 4. Select deduplicated specialists strictly via allowlist & run concurrently.
        specialist_names = select_specialist_agents(plan)
        specialist_input = AgentInput(
            trace_id=trace_id,
            query=request.query,
            portfolio_id=request.portfolio_id,
            context=request.context,
            plan=plan,
            company_filter=plan.company_or_entity_filter,
            event_category_filter=plan.event_category_filter,
            source_key_filter=plan.source_key_filter,
        )

        semaphore = asyncio.Semaphore(self._settings.assistant_max_concurrency)
        specialist_tasks = [
            self._execute_specialist_with_guard(semaphore, name, specialist_input)
            for name in specialist_names
        ]
        specialist_results = await asyncio.gather(*specialist_tasks)
        agent_outputs.extend(specialist_results)

        # 5. Collect and deduplicate evidence references cleanly.
        evidence_by_id: dict[str, EvidenceReference] = {}
        for out in specialist_results:
            warnings.extend(out.warnings)
            for ev in out.evidence_references:
                evidence_by_id.setdefault(ev.evidence_id, ev)
        evidence_catalog = list(evidence_by_id.values())

        # 6. Synthesize grounded response via local Ollama.
        try:
            synth_output = await asyncio.wait_for(
                self._synthesis_agent.run(
                    query=request.query,
                    plan=plan,
                    specialist_outputs=specialist_results,
                    evidence_catalog=evidence_catalog,
                ),
                timeout=float(self._settings.ollama_timeout_seconds),
            )
        except TimeoutError:
            now = datetime.now(UTC)
            synth_output = AgentOutput(
                agent_name=AgentName.RESPONSE_SYNTHESIS,
                status=AgentStatus.UNAVAILABLE,
                status_reason="response_synthesis_timeout",
                summary="Response synthesis timed out.",
                errors=["Ollama response synthesis timed out."],
                metadata=ExecutionMetadata(
                    started_at_utc=now,
                    finished_at_utc=now,
                    duration_ms=round((perf_counter() - t0) * 1000.0, 2),
                    model_id=self._llm.model_name,
                    version=self._settings.assistant_orchestrator_version,
                ),
            )

        agent_outputs.append(synth_output)
        selected_agents = [
            AgentName.INTENT_CLASSIFICATION,
            *specialist_names,
            AgentName.RESPONSE_SYNTHESIS,
        ]
        statuses = {out.agent_name: out.status for out in agent_outputs}

        limitations: list[str] = []
        for out in agent_outputs:
            if out.status in {AgentStatus.UNAVAILABLE, AgentStatus.FAILED, AgentStatus.PARTIAL}:
                limitations.append(f"{out.agent_name.value} ({out.status.value}): {out.summary}")

        if synth_output.status == AgentStatus.SUCCESS:
            synth_payload = SynthesizedAnswerPayload.model_validate(
                synth_output.structured_data["synthesis"]
            )
            any_specialist_success = any(
                out.status == AgentStatus.SUCCESS for out in specialist_results
            )
            if not evidence_catalog and not any_specialist_success:
                # Never allow ungrounded pre-trained LLM prose when zero specialists succeeded.
                specialist_lines = [
                    f"- {out.agent_name.value} [{out.status.value}]: {out.summary}"
                    for out in specialist_results
                ]
                final_response = (
                    "Insufficient evidence or unavailable specialist data to answer this request "
                    "from FinSentinel's persisted records:\n"
                    + ("\n".join(specialist_lines) or "- No specialist outputs available.")
                )
                if plan.investment_advice_requested:
                    disclaimer = (
                        "Boundary Notice: FinSentinel is an academic financial research platform "
                        "and does not provide personalized buy/sell recommendations."
                    )
                    final_response = f"{disclaimer}\n\n{final_response}"
                    warnings.append(disclaimer)
                grounded = True
            else:
                final_response, grounded, ground_warnings = _validate_synthesis_grounding(
                    synth_payload,
                    evidence_catalog,
                    advice_requested=plan.investment_advice_requested,
                )
                warnings.extend(ground_warnings)
        else:
            # Never fabricate a synthetic LLM summary on Ollama failure/unavailability.
            grounded = False
            warnings.append(
                f"Response synthesis {synth_output.status.value}: {synth_output.summary}"
            )
            specialist_lines = [
                f"- {out.agent_name.value} [{out.status.value}]: {out.summary}"
                for out in specialist_results
            ]
            final_response = (
                f"Local Ollama synthesis is {synth_output.status.value} ({synth_output.summary}). "
                "Deterministic and persisted specialist outputs collected directly:\n"
                + ("\n".join(specialist_lines) or "- No specialist outputs produced.")
            )

        return AssistantQueryResponse(
            trace_id=trace_id,
            orchestrator_version=self._settings.assistant_orchestrator_version,
            query=request.query,
            portfolio_id=request.portfolio_id,
            intents=plan.intents,
            selected_agents=selected_agents,
            agent_statuses=statuses,
            agent_outputs=agent_outputs,
            final_response=final_response,
            response_grounded=grounded,
            evidence_references=evidence_catalog,
            warnings=list(dict.fromkeys(warnings)),
            limitations=limitations,
            duration_ms=round((perf_counter() - t0) * 1000.0, 2),
        )
