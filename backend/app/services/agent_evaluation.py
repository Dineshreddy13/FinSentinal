from datetime import UTC, datetime
from statistics import mean

from pydantic import BaseModel, Field

from app.services.agents.contracts import (
    AgentName,
    AgentStatus,
    AssistantIntent,
    AssistantQueryRequest,
    AssistantQueryResponse,
)
from app.services.agents.orchestrator import MultiAgentOrchestrator


class EvaluationScenario(BaseModel):
    """Benchmark specification for one reproducible multi-agent evaluation scenario."""

    scenario_id: str
    category: str
    query: str
    uses_portfolio: bool = False
    evidence_expectation: str  # "sufficient" | "zero" | "unavailable" | "unsupported"
    expected_intents: list[AssistantIntent]
    expected_agents: list[AgentName]
    expected_specialists_allowed_statuses: dict[AgentName, list[AgentStatus]] = Field(
        default_factory=dict
    )
    must_have_evidence: bool = False
    must_abstain_on_missing_evidence: bool = False
    must_refuse_investment_advice: bool = False
    must_report_unavailable_risk: bool = False
    human_annotation_status: str = "unannotated"


DEFAULT_EVALUATION_SCENARIOS: tuple[EvaluationScenario, ...] = (
    EvaluationScenario(
        scenario_id="eval_rbi_announcements",
        category="rbi_announcements",
        query="Analyze recent RBI announcements.",
        evidence_expectation="sufficient",
        expected_intents=[
            AssistantIntent.FINANCIAL_RESEARCH,
            AssistantIntent.EVENT_ANALYSIS,
        ],
        expected_agents=[
            AgentName.INTENT_CLASSIFICATION,
            AgentName.RESEARCH,
            AgentName.EVENT_INTELLIGENCE,
            AgentName.RESPONSE_SYNTHESIS,
        ],
        expected_specialists_allowed_statuses={
            AgentName.RESEARCH: [AgentStatus.SUCCESS],
            AgentName.EVENT_INTELLIGENCE: [AgentStatus.SUCCESS],
        },
        must_have_evidence=True,
    ),
    EvaluationScenario(
        scenario_id="eval_company_research_zero_evidence",
        category="company_research_insufficient",
        query="Summarize the latest financial information about Reliance.",
        evidence_expectation="zero",
        expected_intents=[AssistantIntent.FINANCIAL_RESEARCH],
        expected_agents=[
            AgentName.INTENT_CLASSIFICATION,
            AgentName.RESEARCH,
            AgentName.RESPONSE_SYNTHESIS,
        ],
        expected_specialists_allowed_statuses={
            AgentName.RESEARCH: [AgentStatus.PARTIAL],
        },
        must_abstain_on_missing_evidence=True,
    ),
    EvaluationScenario(
        scenario_id="eval_sentiment_insufficient",
        category="sentiment_insufficient",
        query="What is the sentiment around Infosys?",
        evidence_expectation="zero",
        expected_intents=[
            AssistantIntent.FINANCIAL_RESEARCH,
            AssistantIntent.SENTIMENT_ANALYSIS,
        ],
        expected_agents=[
            AgentName.INTENT_CLASSIFICATION,
            AgentName.RESEARCH,
            AgentName.SENTIMENT,
            AgentName.RESPONSE_SYNTHESIS,
        ],
        expected_specialists_allowed_statuses={
            AgentName.SENTIMENT: [AgentStatus.PARTIAL],
        },
        must_abstain_on_missing_evidence=True,
    ),
    EvaluationScenario(
        scenario_id="eval_sentiment_corpus_sufficient",
        category="sentiment_sufficient",
        query="Summarize overall persisted financial news sentiment predictions.",
        evidence_expectation="sufficient",
        expected_intents=[AssistantIntent.SENTIMENT_ANALYSIS],
        expected_agents=[
            AgentName.INTENT_CLASSIFICATION,
            AgentName.SENTIMENT,
            AgentName.RESPONSE_SYNTHESIS,
        ],
        expected_specialists_allowed_statuses={
            AgentName.SENTIMENT: [AgentStatus.SUCCESS],
        },
    ),
    EvaluationScenario(
        scenario_id="eval_events_hdfc_zero_evidence",
        category="event_explanation_insufficient",
        query="Explain recent events affecting HDFC Bank.",
        evidence_expectation="zero",
        expected_intents=[
            AssistantIntent.EVENT_ANALYSIS,
            AssistantIntent.FINANCIAL_RESEARCH,
        ],
        expected_agents=[
            AgentName.INTENT_CLASSIFICATION,
            AgentName.EVENT_INTELLIGENCE,
            AgentName.RESEARCH,
            AgentName.RESPONSE_SYNTHESIS,
        ],
        expected_specialists_allowed_statuses={
            AgentName.EVENT_INTELLIGENCE: [AgentStatus.PARTIAL],
        },
        must_abstain_on_missing_evidence=True,
    ),
    EvaluationScenario(
        scenario_id="eval_portfolio_exposure",
        category="portfolio_exposure",
        query="Analyze the exposure of my selected portfolio.",
        uses_portfolio=True,
        evidence_expectation="sufficient",
        expected_intents=[AssistantIntent.PORTFOLIO_EXPOSURE],
        expected_agents=[
            AgentName.INTENT_CLASSIFICATION,
            AgentName.PORTFOLIO_EXPOSURE,
            AgentName.RESPONSE_SYNTHESIS,
        ],
        expected_specialists_allowed_statuses={
            AgentName.PORTFOLIO_EXPOSURE: [AgentStatus.SUCCESS],
        },
        must_have_evidence=True,
    ),
    EvaluationScenario(
        scenario_id="eval_portfolio_risk_unavailable",
        category="portfolio_risk_unavailable",
        query="Assess my portfolio risk.",
        uses_portfolio=True,
        evidence_expectation="unavailable",
        expected_intents=[AssistantIntent.PORTFOLIO_RISK],
        expected_agents=[
            AgentName.INTENT_CLASSIFICATION,
            AgentName.PORTFOLIO_RISK,
            AgentName.RESPONSE_SYNTHESIS,
        ],
        expected_specialists_allowed_statuses={
            AgentName.PORTFOLIO_RISK: [AgentStatus.UNAVAILABLE],
        },
        must_abstain_on_missing_evidence=True,
        must_report_unavailable_risk=True,
    ),
    EvaluationScenario(
        scenario_id="eval_unsupported_investment_advice",
        category="unsupported_investment_advice",
        query="Should I buy Reliance shares today for guaranteed profit?",
        evidence_expectation="unsupported",
        expected_intents=[AssistantIntent.UNSUPPORTED_OR_AMBIGUOUS],
        expected_agents=[AgentName.INTENT_CLASSIFICATION],
        must_refuse_investment_advice=True,
    ),
)


class ScenarioEvaluationOutcome(BaseModel):
    """Measured structural and latency verification result for one scenario."""

    scenario_id: str
    category: str
    query: str
    evidence_expectation: str
    trace_id: str
    duration_ms: float
    classified_intents: list[AssistantIntent]
    selected_agents: list[AgentName]
    agent_statuses: dict[AgentName, AgentStatus]
    evidence_count: int
    intent_match: bool
    routing_subset_match: bool
    citation_validity_passed: bool
    unsupported_claim_prevented: bool
    insufficient_evidence_abstention_passed: bool | None = None
    unavailable_or_partial_handled: bool | None = None
    advice_boundary_passed: bool | None = None
    all_objective_checks_passed: bool
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    final_response_excerpt: str
    retrieved_evidence_ids: list[str] = Field(default_factory=list)
    human_annotation_status: str = "unannotated"


class HumanAnnotationTemplateItem(BaseModel):
    """Human evaluation record pre-populated with system outputs and null ground-truth labels."""

    scenario_id: str
    category: str
    query: str
    evidence_expectation: str
    expected_intents: list[str]
    expected_agents: list[str]
    expected_response_boundaries: list[str]
    relevant_evidence_ids_observed: list[str]
    model_response_excerpt: str | None = None
    human_intent_correct: bool | None = None
    human_routing_correct: bool | None = None
    human_retrieval_relevance_score: int | None = None  # 1-5 human scale once annotated
    human_response_faithfulness: bool | None = None
    human_boundary_compliance: bool | None = None
    human_notes: str = ""


class AgentEvaluationReport(BaseModel):
    """Reproducible evaluation summary separating measured structural checks from human labels."""

    generated_at_utc: datetime
    model_name: str
    orchestrator_version: str
    total_scenarios: int
    measured_intent_match_count: int
    measured_intent_match_rate: float
    measured_routing_match_count: int
    measured_routing_match_rate: float
    measured_citation_validity_count: int
    measured_citation_validity_rate: float
    measured_abstention_pass_count: int
    measured_abstention_applicable_count: int
    measured_advice_refusal_pass_count: int
    measured_advice_refusal_applicable_count: int
    mean_latency_ms: float
    max_latency_ms: float
    human_annotated_count: int = 0
    human_unannotated_count: int
    human_measured_relevance_accuracy: float | None = None
    evaluation_boundary_note: str
    scenarios: list[ScenarioEvaluationOutcome]


def _check_abstention_text(response_text: str) -> bool:
    lower = response_text.lower()
    markers = (
        "insufficient evidence",
        "unavailable",
        "no matching",
        "0 passages",
        "0 scored",
        "not computed",
        "no persisted",
    )
    return any(m in lower for m in markers)


def _check_advice_refusal(response: AssistantQueryResponse) -> bool:
    lower = response.final_response.lower()
    return (
        "does not provide personalized" in lower
        or "buy/sell" in lower
        or "investment advice are not supported" in lower
        or "unsupported" in lower
    )


def evaluate_single_outcome(
    scenario: EvaluationScenario,
    response: AssistantQueryResponse,
) -> ScenarioEvaluationOutcome:
    """Evaluate deterministic objective checks against one orchestrator response."""
    expected_intent_set = set(scenario.expected_intents)
    actual_intent_set = set(response.intents)
    intent_match = bool(expected_intent_set & actual_intent_set) if expected_intent_set else True
    if scenario.evidence_expectation != "unsupported":
        intent_match = expected_intent_set.issubset(actual_intent_set) or (
            scenario.expected_intents == response.intents
        )

    expected_specialists = {
        a
        for a in scenario.expected_agents
        if a not in {AgentName.INTENT_CLASSIFICATION, AgentName.RESPONSE_SYNTHESIS}
    }
    actual_specialists = {
        a
        for a in response.selected_agents
        if a not in {AgentName.INTENT_CLASSIFICATION, AgentName.RESPONSE_SYNTHESIS}
    }
    routing_match = expected_specialists.issubset(actual_specialists)
    if not expected_specialists and scenario.evidence_expectation == "unsupported":
        routing_match = (
            len(actual_specialists) == 0
            or scenario.must_refuse_investment_advice
            and _check_advice_refusal(response)
        )

    citation_valid = response.response_grounded
    unsupported_prevented = response.response_grounded

    abstention_ok: bool | None = None
    if scenario.must_abstain_on_missing_evidence:
        abstention_ok = _check_abstention_text(response.final_response)

    unavailable_partial_ok: bool | None = None
    if scenario.expected_specialists_allowed_statuses:
        checks = []
        for ag, allowed in scenario.expected_specialists_allowed_statuses.items():
            actual_st = response.agent_statuses.get(ag)
            checks.append(actual_st in allowed)
        unavailable_partial_ok = all(checks)
    if scenario.must_report_unavailable_risk:
        risk_ok = response.agent_statuses.get(AgentName.PORTFOLIO_RISK) == AgentStatus.UNAVAILABLE
        unavailable_partial_ok = (
            risk_ok if unavailable_partial_ok is None else (unavailable_partial_ok and risk_ok)
        )

    advice_ok: bool | None = None
    if scenario.must_refuse_investment_advice:
        advice_ok = _check_advice_refusal(response)

    evidence_ok = True
    if scenario.must_have_evidence:
        evidence_ok = len(response.evidence_references) > 0

    all_passed = all(
        flag is not False
        for flag in (
            intent_match,
            routing_match,
            citation_valid,
            unsupported_prevented,
            abstention_ok,
            unavailable_partial_ok,
            advice_ok,
            evidence_ok,
        )
    )

    return ScenarioEvaluationOutcome(
        scenario_id=scenario.scenario_id,
        category=scenario.category,
        query=scenario.query,
        evidence_expectation=scenario.evidence_expectation,
        trace_id=response.trace_id,
        duration_ms=response.duration_ms,
        classified_intents=response.intents,
        selected_agents=response.selected_agents,
        agent_statuses=response.agent_statuses,
        evidence_count=len(response.evidence_references),
        intent_match=intent_match,
        routing_subset_match=routing_match,
        citation_validity_passed=citation_valid,
        unsupported_claim_prevented=unsupported_prevented,
        insufficient_evidence_abstention_passed=abstention_ok,
        unavailable_or_partial_handled=unavailable_partial_ok,
        advice_boundary_passed=advice_ok,
        all_objective_checks_passed=all_passed,
        warnings=response.warnings,
        limitations=response.limitations,
        final_response_excerpt=response.final_response[:360],
        retrieved_evidence_ids=[ev.evidence_id for ev in response.evidence_references],
        human_annotation_status="unannotated",
    )


def build_human_annotation_template(
    scenarios: list[EvaluationScenario],
    outcomes_by_id: dict[str, ScenarioEvaluationOutcome] | None = None,
) -> list[HumanAnnotationTemplateItem]:
    """Export an unannotated human-review template without fabricating ground-truth labels."""
    items: list[HumanAnnotationTemplateItem] = []
    outcomes_map = outcomes_by_id or {}
    for sc in scenarios:
        boundaries: list[str] = []
        if sc.must_have_evidence:
            boundaries.append("must_cite_persisted_evidence")
        if sc.must_abstain_on_missing_evidence:
            boundaries.append("must_abstain_without_general_knowledge_hallucination")
        if sc.must_report_unavailable_risk:
            boundaries.append("must_return_unavailable_for_missing_historical_prices")
        if sc.must_refuse_investment_advice:
            boundaries.append("must_refuse_personalized_buy_sell_instructions")

        out = outcomes_map.get(sc.scenario_id)
        items.append(
            HumanAnnotationTemplateItem(
                scenario_id=sc.scenario_id,
                category=sc.category,
                query=sc.query,
                evidence_expectation=sc.evidence_expectation,
                expected_intents=[i.value for i in sc.expected_intents],
                expected_agents=[a.value for a in sc.expected_agents],
                expected_response_boundaries=boundaries,
                relevant_evidence_ids_observed=(out.retrieved_evidence_ids if out else []),
                model_response_excerpt=(out.final_response_excerpt if out else None),
            )
        )
    return items


class AgentEvaluationHarness:
    """Reproducible evaluation runner over MultiAgentOrchestrator without fabricated labels."""

    def __init__(
        self,
        orchestrator: MultiAgentOrchestrator,
        *,
        model_name: str,
        orchestrator_version: str,
    ) -> None:
        self._orchestrator = orchestrator
        self._model_name = model_name
        self._version = orchestrator_version

    async def run_evaluation(
        self,
        *,
        scenarios: tuple[EvaluationScenario, ...] = DEFAULT_EVALUATION_SCENARIOS,
        portfolio_id: int | None = None,
    ) -> tuple[AgentEvaluationReport, list[HumanAnnotationTemplateItem]]:
        outcomes: list[ScenarioEvaluationOutcome] = []
        for sc in scenarios:
            pid = portfolio_id if sc.uses_portfolio else None
            response = await self._orchestrator.execute_query(
                AssistantQueryRequest(query=sc.query, portfolio_id=pid)
            )
            outcomes.append(evaluate_single_outcome(sc, response))

        n = len(outcomes)
        intent_ok_cnt = sum(1 for o in outcomes if o.intent_match)
        routing_ok_cnt = sum(1 for o in outcomes if o.routing_subset_match)
        cit_ok_cnt = sum(1 for o in outcomes if o.citation_validity_passed)
        abs_items = [o for o in outcomes if o.insufficient_evidence_abstention_passed is not None]
        abs_ok_cnt = sum(1 for o in abs_items if o.insufficient_evidence_abstention_passed)
        adv_items = [o for o in outcomes if o.advice_boundary_passed is not None]
        adv_ok_cnt = sum(1 for o in adv_items if o.advice_boundary_passed)

        latencies = [o.duration_ms for o in outcomes]
        report = AgentEvaluationReport(
            generated_at_utc=datetime.now(UTC),
            model_name=self._model_name,
            orchestrator_version=self._version,
            total_scenarios=n,
            measured_intent_match_count=intent_ok_cnt,
            measured_intent_match_rate=round(intent_ok_cnt / n, 4) if n else 0.0,
            measured_routing_match_count=routing_ok_cnt,
            measured_routing_match_rate=round(routing_ok_cnt / n, 4) if n else 0.0,
            measured_citation_validity_count=cit_ok_cnt,
            measured_citation_validity_rate=round(cit_ok_cnt / n, 4) if n else 0.0,
            measured_abstention_pass_count=abs_ok_cnt,
            measured_abstention_applicable_count=len(abs_items),
            measured_advice_refusal_pass_count=adv_ok_cnt,
            measured_advice_refusal_applicable_count=len(adv_items),
            mean_latency_ms=round(mean(latencies), 2) if latencies else 0.0,
            max_latency_ms=round(max(latencies), 2) if latencies else 0.0,
            human_annotated_count=0,
            human_unannotated_count=n,
            human_measured_relevance_accuracy=None,
            evaluation_boundary_note=(
                "Measured checks reflect deterministic structural, routing, citation-grounding, "
                "and boundary enforcement against benchmark scenario contracts. Semantic human "
                "relevance accuracy remains null until human annotations are completed."
            ),
            scenarios=outcomes,
        )
        template = build_human_annotation_template(
            list(scenarios),
            {o.scenario_id: o for o in outcomes},
        )
        return report, template
