import json
import re
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.repositories.assistant import AssistantReadRepository
from app.integrations.llm import (
    LLMConnectionError,
    LLMModelUnavailableError,
    LLMOutputValidationError,
    LLMTimeoutError,
    LocalLLMClientProtocol,
)
from app.integrations.market_data.base import AuthorizedHistoricalPriceProvider
from app.services.agents.contracts import (
    AgentInput,
    AgentName,
    AgentOutput,
    AgentStatus,
    EvidenceReference,
    ExecutionMetadata,
    IntentClassificationPlan,
    SynthesizedAnswerPayload,
)
from app.services.event_taxonomy import TAXONOMY_VERSION, EventCategory
from app.services.portfolio_exposure import (
    EXPOSURE_BOUNDARY_NOTE,
    PortfolioManagementService,
    PortfolioNotFoundError,
)
from app.services.rag_embeddings import LocalEmbeddingService
from app.services.rag_retrieval import RAG_BOUNDARY_NOTE, RagRetrievalQuery, RagRetrievalService
from app.services.read_queries import ResearchQueryService
from app.services.risk_contracts import DataFrequency
from app.services.risk_engine import PortfolioRiskService

_PLACEHOLDER_STRINGS = {"none", "null", "n/a", "na", "all", "unknown", ""}
_ADVICE_REQUEST_RE = re.compile(
    r"\b(?:"
    r"should\s+i\s+(?:buy|sell|hold|invest|exit|short|long)|"
    r"recommend(?:ation)?\s+(?:to\s+)?(?:buy|sell|invest)|"
    r"what\s+stocks?\s+(?:to|should\s+i)\s+(?:buy|sell)|"
    r"give\s+me\s+(?:a\s+)?(?:buy|sell)\s+(?:call|target|signal)|"
    r"target\s+price\s+for|guarantee(?:d)?\s+return"
    r")\b",
    re.IGNORECASE,
)
_VALID_EVENT_CATEGORIES = {cat.value for cat in EventCategory}
_QUERY_TOKEN_RE = re.compile(r"[A-Za-z0-9]{3,}")
_QUERY_STOPWORDS = {
    "analyze",
    "what",
    "latest",
    "recent",
    "around",
    "about",
    "explain",
    "affecting",
    "summary",
    "summarize",
    "financial",
    "information",
    "portfolio",
    "exposure",
    "risk",
    "sentiment",
    "events",
    "announcements",
    "selected",
    "assess",
}


def _sanitize_optional_filter(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if cleaned.lower() in _PLACEHOLDER_STRINGS:
        return None
    return cleaned


def _extract_query_terms(query: str) -> list[str]:
    tokens = [tok for tok in _QUERY_TOKEN_RE.findall(query) if tok.lower() not in _QUERY_STOPWORDS]
    return list(dict.fromkeys(tokens))


def _build_metadata(
    started_at: datetime,
    t0: float,
    *,
    model_id: str | None = None,
    model_revision: str | None = None,
    version: str | None = None,
    assumptions: list[str] | None = None,
) -> ExecutionMetadata:
    return ExecutionMetadata(
        started_at_utc=started_at,
        finished_at_utc=datetime.now(UTC),
        duration_ms=round((perf_counter() - t0) * 1000.0, 2),
        model_id=model_id,
        model_revision=model_revision,
        version=version,
        assumptions=assumptions or [],
    )


class IntentClassificationAgent:
    """Classifies user queries into typed allowlisted orchestrator plans via local Ollama."""

    name = AgentName.INTENT_CLASSIFICATION

    def __init__(self, llm: LocalLLMClientProtocol, settings: Settings | None = None) -> None:
        self._llm = llm
        self._settings = settings or get_settings()

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        started_at = datetime.now(UTC)
        t0 = perf_counter()

        valid_cats = ", ".join(sorted(_VALID_EVENT_CATEGORIES))
        system_prompt = (
            "You are the Intent Classification Agent for FinSentinel, a NIFTY 50 academic "
            "financial research and portfolio risk platform.\n"
            "Classify the user request strictly using the JSON schema.\n"
            "Available intents:\n"
            "- financial_research: document/news/regulatory passage retrieval via RAG\n"
            "- event_analysis: persisted structured financial events and entity relationships\n"
            "- sentiment_analysis: persisted FinBERT sentiment predictions\n"
            "- portfolio_exposure: deterministic event overlap against a persisted portfolio\n"
            "- portfolio_risk: deterministic quantitative volatility/VaR/Sharpe metrics\n"
            "- unsupported_or_ambiguous: off-topic, impossible, or unclassifiable requests\n\n"
            "Guidelines:\n"
            "- Multi-intent queries may combine relevant intents.\n"
            "- Broad company information summaries typically combine financial_research, "
            "event_analysis, and sentiment_analysis.\n"
            "- Event questions combine event_analysis and financial_research.\n"
            "- Regulatory announcements (RBI/SEBI) combine financial_research and event_analysis.\n"
            "- Set company_or_entity_filter to a short entity name/ticker (e.g. RBI, SEBI, "
            "RELIANCE, TCS, INFY, HDFCBANK) ONLY if explicitly named, else null.\n"
            f"- Set event_category_filter ONLY from [{valid_cats}] if explicitly targeted, "
            "else null.\n"
            "- Never invent filters; set unsupported_or_ambiguous=true only for requests outside "
            "FinSentinel's scope or too vague to act on."
        )
        portfolio_hint = (
            f"portfolio_id={agent_input.portfolio_id}"
            if agent_input.portfolio_id is not None
            else "portfolio_id=none"
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": f"Query: {agent_input.query}\nContext hint: {portfolio_hint}",
            },
        ]

        try:
            plan, llm_metrics = await self._llm.generate_structured(
                messages=messages,
                schema_model=IntentClassificationPlan,
                temperature=0.0,
            )
        except (LLMConnectionError, LLMModelUnavailableError, LLMTimeoutError) as exc:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.UNAVAILABLE,
                status_reason="ollama_unavailable",
                summary=f"Intent classification unavailable: {exc}",
                errors=[str(exc)],
                metadata=_build_metadata(
                    started_at,
                    t0,
                    model_id=self._llm.model_name,
                    version=self._settings.assistant_orchestrator_version,
                ),
            )
        except LLMOutputValidationError as exc:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.FAILED,
                status_reason="invalid_structured_intent_output",
                summary=f"Intent classification returned invalid structured output: {exc}",
                errors=[str(exc)],
                metadata=_build_metadata(
                    started_at,
                    t0,
                    model_id=self._llm.model_name,
                    version=self._settings.assistant_orchestrator_version,
                ),
            )

        # Sanitize placeholder optional strings emitted by compact local models.
        plan.company_or_entity_filter = _sanitize_optional_filter(plan.company_or_entity_filter)
        plan.source_key_filter = _sanitize_optional_filter(plan.source_key_filter)
        cleaned_cat = _sanitize_optional_filter(plan.event_category_filter)
        if cleaned_cat and cleaned_cat not in _VALID_EVENT_CATEGORIES:
            cleaned_cat = None
        plan.event_category_filter = cleaned_cat

        # Deterministic investment-advice boundary flag regardless of LLM phrasing.
        if _ADVICE_REQUEST_RE.search(agent_input.query):
            plan.investment_advice_requested = True

        return AgentOutput(
            agent_name=self.name,
            status=AgentStatus.SUCCESS,
            summary=f"Classified intents: {[i.value for i in plan.intents]}",
            structured_data={
                "plan": plan.model_dump(mode="json"),
                "llm_metrics": llm_metrics,
            },
            warnings=(
                [
                    "User query appears to request personalized investment advice; "
                    "buy/sell instructions are prohibited."
                ]
                if plan.investment_advice_requested
                else []
            ),
            metadata=_build_metadata(
                started_at,
                t0,
                model_id=self._llm.model_name,
                version=self._settings.assistant_orchestrator_version,
                assumptions=[
                    "Structured Pydantic JSON schema validated after local Ollama generation."
                ],
            ),
        )


class ResearchAgent:
    """Retrieves grounded news, events, and authorized passages via hybrid pgvector + FTS."""

    name = AgentName.RESEARCH

    def __init__(
        self,
        embedding_service: LocalEmbeddingService,
        settings: Settings | None = None,
    ) -> None:
        self._embeddings = embedding_service
        self._settings = settings or get_settings()

    def run_sync(self, session: Session, agent_input: AgentInput) -> AgentOutput:
        started_at = datetime.now(UTC)
        t0 = perf_counter()

        retrieval_service = RagRetrievalService(
            session,
            settings=self._settings,
            embedding_service=self._embeddings,
        )
        try:
            result = retrieval_service.retrieve(
                RagRetrievalQuery(
                    query=agent_input.query,
                    top_k=6,
                    company=agent_input.company_filter,
                    event_category=agent_input.event_category_filter,
                    source_key=agent_input.source_key_filter,
                )
            )
            # If filtered RAG returned 0 results cleanly, retry unfiltered only as diagnostic note?
            # Never mix unfiltered results silently under a company filter; keep empty transparent.
        except Exception as exc:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.FAILED,
                status_reason="rag_retrieval_error",
                summary=f"RAG retrieval failed: {exc}",
                errors=[f"{type(exc).__name__}: {exc}"],
                metadata=_build_metadata(
                    started_at,
                    t0,
                    model_id=self._settings.rag_embedding_model_id,
                    model_revision=self._settings.rag_embedding_model_revision,
                    version=self._settings.rag_pipeline_version,
                ),
            )

        evidence_refs: list[EvidenceReference] = []
        serialized_hits: list[dict[str, Any]] = []
        for hit in result.results:
            ev_id = f"rag_chunk_{hit.chunk_id}"
            evidence_refs.append(
                EvidenceReference(
                    evidence_id=ev_id,
                    source_type="rag_passage",
                    source_key=hit.source_key,
                    source_name=hit.source_name,
                    title=hit.title,
                    url=hit.canonical_url,
                    timestamp_utc=hit.published_at_utc,
                    excerpt=hit.passage_text[:360],
                    metadata={
                        "document_id": hit.document_id,
                        "document_key": hit.document_key,
                        "source_kind": hit.source_kind,
                        "event_category": hit.event_category,
                        "semantic_score": hit.semantic_score,
                        "lexical_score": hit.lexical_score,
                        "combined_score": hit.combined_score,
                        "retrieval_channels": hit.retrieval_channels,
                        "embedding_model_id": hit.embedding_model_id,
                        "embedding_model_revision": hit.embedding_model_revision,
                    },
                )
            )
            serialized_hits.append(
                {
                    "evidence_id": ev_id,
                    "title": hit.title,
                    "source_kind": hit.source_kind,
                    "event_category": hit.event_category,
                    "semantic_score": hit.semantic_score,
                    "lexical_score": hit.lexical_score,
                    "combined_score": hit.combined_score,
                    "passage_text": hit.passage_text[:500],
                    "canonical_url": hit.canonical_url,
                    "published_at_utc": (
                        hit.published_at_utc.isoformat() if hit.published_at_utc else None
                    ),
                }
            )

        if not result.results:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.PARTIAL,
                status_reason="no_matching_rag_passages",
                summary=(
                    "Hybrid RAG retrieval returned 0 passages matching the query and filters."
                ),
                structured_data={
                    "result_count": 0,
                    "company_filter": agent_input.company_filter,
                    "event_category_filter": agent_input.event_category_filter,
                    "boundary_note": RAG_BOUNDARY_NOTE,
                    "passages": [],
                },
                warnings=["No matching indexed RAG passages were found."],
                metadata=_build_metadata(
                    started_at,
                    t0,
                    model_id=self._settings.rag_embedding_model_id,
                    model_revision=self._settings.rag_embedding_model_revision,
                    version=self._settings.rag_pipeline_version,
                    assumptions=[RAG_BOUNDARY_NOTE],
                ),
            )

        return AgentOutput(
            agent_name=self.name,
            status=AgentStatus.SUCCESS,
            summary=f"Retrieved {len(result.results)} grounded RAG passages via RRF hybrid search.",
            structured_data={
                "result_count": len(result.results),
                "ranking_strategy": result.ranking_strategy,
                "semantic_candidate_count": result.semantic_candidate_count,
                "lexical_candidate_count": result.lexical_candidate_count,
                "boundary_note": RAG_BOUNDARY_NOTE,
                "passages": serialized_hits,
            },
            evidence_references=evidence_refs,
            metadata=_build_metadata(
                started_at,
                t0,
                model_id=self._settings.rag_embedding_model_id,
                model_revision=self._settings.rag_embedding_model_revision,
                version=self._settings.rag_pipeline_version,
                assumptions=[RAG_BOUNDARY_NOTE],
            ),
        )


class EventIntelligenceAgent:
    """Reads persisted deduplicated financial events & evidence (no re-extraction)."""

    name = AgentName.EVENT_INTELLIGENCE

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._repo = AssistantReadRepository()

    def run_sync(self, session: Session, agent_input: AgentInput) -> AgentOutput:
        started_at = datetime.now(UTC)
        t0 = perf_counter()

        try:
            query_terms = (
                None if agent_input.company_filter else _extract_query_terms(agent_input.query)
            )
            events = self._repo.find_persisted_events(
                session,
                company_or_entity=agent_input.company_filter,
                event_category=agent_input.event_category_filter,
                query_terms=query_terms,
                limit=8,
            )
        except Exception as exc:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.FAILED,
                status_reason="event_query_error",
                summary=f"Persisted event lookup failed: {exc}",
                errors=[f"{type(exc).__name__}: {exc}"],
                metadata=_build_metadata(started_at, t0, version=TAXONOMY_VERSION),
            )

        evidence_refs: list[EvidenceReference] = []
        serialized_events: list[dict[str, Any]] = []
        for ev in events:
            ev_id = f"event_{ev.id}"
            primary_url = next(
                (
                    e.news_item.canonical_url
                    for e in ev.evidences
                    if e.news_item is not None and e.news_item.canonical_url
                ),
                None,
            )
            primary_source = (
                ev.evidences[0].source_attribution
                if ev.evidences
                else "FinSentinel Event Intelligence"
            )
            entity_list = [
                {
                    "canonical_key": ee.entity.canonical_key if ee.entity else None,
                    "canonical_name": ee.entity.canonical_name if ee.entity else ee.mention_text,
                    "ticker": ee.entity.ticker if ee.entity else None,
                    "relationship_role": ee.relationship_role,
                    "resolution_status": ee.resolution_status,
                }
                for ee in ev.event_entities
            ]
            evidence_refs.append(
                EvidenceReference(
                    evidence_id=ev_id,
                    source_type="financial_event",
                    source_key="finsentinel_events",
                    source_name=primary_source,
                    title=ev.headline,
                    url=primary_url,
                    timestamp_utc=ev.event_date_utc or ev.first_seen_at_utc,
                    excerpt=(
                        ev.evidences[0].evidence_snippet[:300]
                        if ev.evidences and ev.evidences[0].evidence_snippet
                        else None
                    ),
                    metadata={
                        "event_id": ev.id,
                        "event_category": ev.event_category,
                        "extraction_confidence": ev.extraction_confidence,
                        "factual_certainty": ev.factual_certainty,
                        "resolution_status": ev.resolution_status,
                        "needs_review": ev.needs_review,
                        "extraction_version": ev.extraction_version,
                    },
                )
            )
            serialized_events.append(
                {
                    "evidence_id": ev_id,
                    "event_id": ev.id,
                    "event_category": ev.event_category,
                    "headline": ev.headline,
                    "event_date_utc": (
                        ev.event_date_utc.isoformat() if ev.event_date_utc else None
                    ),
                    "extraction_confidence": ev.extraction_confidence,
                    "factual_certainty": ev.factual_certainty,
                    "resolution_status": ev.resolution_status,
                    "needs_review": ev.needs_review,
                    "entities": entity_list,
                    "evidence_count": ev.evidence_count,
                    "url": primary_url,
                }
            )

        if not events:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.PARTIAL,
                status_reason="no_matching_persisted_events",
                summary="No persisted financial events matched the requested entity/topic filter.",
                structured_data={
                    "event_count": 0,
                    "company_filter": agent_input.company_filter,
                    "events": [],
                },
                warnings=["No matching persisted financial events found in PostgreSQL."],
                metadata=_build_metadata(
                    started_at,
                    t0,
                    version=TAXONOMY_VERSION,
                    assumptions=[
                        "Read-only query against persisted events; no re-extraction performed."
                    ],
                ),
            )

        return AgentOutput(
            agent_name=self.name,
            status=AgentStatus.SUCCESS,
            summary=f"Retrieved {len(events)} persisted financial events with supporting evidence.",
            structured_data={
                "event_count": len(events),
                "events": serialized_events,
            },
            evidence_references=evidence_refs,
            metadata=_build_metadata(
                started_at,
                t0,
                version=TAXONOMY_VERSION,
                assumptions=[
                    "Read-only query against persisted events; extraction_confidence differs "
                    "from factual_certainty."
                ],
            ),
        )


class SentimentAgent:
    """Reads persisted FinBERT sentiment predictions (no inference, excludes skipped)."""

    name = AgentName.SENTIMENT

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._repo = AssistantReadRepository()
        self._read_service = ResearchQueryService(settings=self._settings)

    def run_sync(self, session: Session, agent_input: AgentInput) -> AgentOutput:
        started_at = datetime.now(UTC)
        t0 = perf_counter()

        try:
            active_ver = self._repo.get_latest_sentiment_version(
                session, self._settings.finbert_inference_version
            )
            corpus_summary = self._read_service.get_sentiment_summary(
                session, inference_version=active_ver
            )

            entity_matches: list[Any] = []
            if agent_input.company_filter:
                entity_matches = self._repo.find_sentiment_predictions_for_entity(
                    session,
                    company_or_entity=agent_input.company_filter,
                    inference_version=active_ver,
                    limit=20,
                )
        except Exception as exc:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.FAILED,
                status_reason="sentiment_query_error",
                summary=f"Persisted sentiment lookup failed: {exc}",
                errors=[f"{type(exc).__name__}: {exc}"],
                metadata=_build_metadata(
                    started_at,
                    t0,
                    model_id=self._settings.finbert_model_id,
                    model_revision=self._settings.finbert_model_revision,
                    version=self._settings.finbert_inference_version,
                ),
            )

        # Exclude skipped segments from label distributions explicitly.
        if agent_input.company_filter:
            dist = {"positive": 0, "negative": 0, "neutral": 0}
            scored_count = 0
            skipped_count = 0
            skip_reasons: dict[str, int] = {}
            evidence_refs: list[EvidenceReference] = []
            recent_items: list[dict[str, Any]] = []

            for seg, news_item in entity_matches:
                if seg.status == "scored" and seg.predicted_label in dist:
                    dist[seg.predicted_label] += 1
                    scored_count += 1
                    ev_id = f"sentiment_{seg.id}"
                    evidence_refs.append(
                        EvidenceReference(
                            evidence_id=ev_id,
                            source_type="sentiment_prediction",
                            source_key=(
                                news_item.source.source_key if news_item.source else "unknown"
                            ),
                            source_name=(
                                news_item.source.source_name
                                if news_item.source
                                else news_item.source_attribution
                            ),
                            title=news_item.title,
                            url=news_item.canonical_url,
                            timestamp_utc=news_item.published_at_utc,
                            excerpt=(
                                f"Segment={seg.segment_type}#{seg.segment_index}, "
                                f"predicted={seg.predicted_label}, conf={seg.model_confidence}"
                            ),
                            metadata={
                                "news_item_id": seg.news_item_id,
                                "segment_type": seg.segment_type,
                                "predicted_label": seg.predicted_label,
                                "model_confidence": seg.model_confidence,
                                "prob_positive": seg.prob_positive,
                                "prob_negative": seg.prob_negative,
                                "prob_neutral": seg.prob_neutral,
                                "model_id": seg.model_id,
                                "model_revision": seg.model_revision,
                                "inference_version": seg.inference_version,
                            },
                        )
                    )
                    recent_items.append(
                        {
                            "evidence_id": ev_id,
                            "news_item_id": seg.news_item_id,
                            "title": news_item.title,
                            "segment_type": seg.segment_type,
                            "predicted_label": seg.predicted_label,
                            "model_confidence": seg.model_confidence,
                        }
                    )
                else:
                    skipped_count += 1
                    reason = seg.skip_reason or seg.status
                    skip_reasons[reason] = skip_reasons.get(reason, 0) + 1

            status = AgentStatus.SUCCESS if scored_count > 0 else AgentStatus.PARTIAL
            reason = None if scored_count > 0 else "no_scored_sentiment_for_entity"
            return AgentOutput(
                agent_name=self.name,
                status=status,
                status_reason=reason,
                summary=(
                    f"Entity filter '{agent_input.company_filter}': {scored_count} scored "
                    f"FinBERT segments (dist={dist}); {skipped_count} skipped segments excluded."
                ),
                structured_data={
                    "scope": "entity_filtered",
                    "company_filter": agent_input.company_filter,
                    "inference_version": active_ver,
                    "scored_segments": scored_count,
                    "skipped_segments": skipped_count,
                    "skip_reasons": skip_reasons,
                    "label_distribution": dist,
                    "scored_samples": recent_items[:10],
                    "evaluation_boundary": corpus_summary.evaluation_boundary.note,
                },
                evidence_references=evidence_refs[:10],
                warnings=(
                    [
                        f"No scored FinBERT segments matched '{agent_input.company_filter}'; "
                        "do not infer neutral sentiment from missing coverage."
                    ]
                    if scored_count == 0
                    else []
                ),
                metadata=_build_metadata(
                    started_at,
                    t0,
                    model_id=corpus_summary.model_id,
                    model_revision=corpus_summary.model_revision,
                    version=active_ver,
                    assumptions=[
                        "Skipped segments are excluded from sentiment distributions.",
                        corpus_summary.evaluation_boundary.note,
                    ],
                ),
            )

        # Corpus-wide persisted sentiment summary when no entity filter is targeted
        return AgentOutput(
            agent_name=self.name,
            status=AgentStatus.SUCCESS,
            summary=(
                f"Persisted corpus sentiment (v{active_ver}): "
                f"{corpus_summary.scored_segments} scored segments "
                f"(pos={corpus_summary.label_distribution.positive}, "
                f"neg={corpus_summary.label_distribution.negative}, "
                f"neu={corpus_summary.label_distribution.neutral}); "
                f"{corpus_summary.skipped_segments} skipped segments excluded."
            ),
            structured_data={
                "scope": "corpus_summary",
                "inference_version": corpus_summary.inference_version,
                "scored_segments": corpus_summary.scored_segments,
                "skipped_segments": corpus_summary.skipped_segments,
                "skip_reasons": corpus_summary.skip_reasons,
                "label_distribution": corpus_summary.label_distribution.model_dump(mode="json"),
                "evaluation_boundary": corpus_summary.evaluation_boundary.note,
            },
            metadata=_build_metadata(
                started_at,
                t0,
                model_id=corpus_summary.model_id,
                model_revision=corpus_summary.model_revision,
                version=corpus_summary.inference_version,
                assumptions=[
                    "Skipped segments are excluded from sentiment distributions.",
                    corpus_summary.evaluation_boundary.note,
                ],
            ),
        )


class PortfolioExposureAgent:
    """Runs deterministic event-to-portfolio exposure matching over PostgreSQL holdings."""

    name = AgentName.PORTFOLIO_EXPOSURE

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._service = PortfolioManagementService()

    def run_sync(self, session: Session, agent_input: AgentInput) -> AgentOutput:
        started_at = datetime.now(UTC)
        t0 = perf_counter()

        if agent_input.portfolio_id is None:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.UNAVAILABLE,
                status_reason="portfolio_id_required",
                summary="Portfolio exposure analysis requires a valid portfolio_id.",
                warnings=["No portfolio_id was provided in the request."],
                metadata=_build_metadata(
                    started_at,
                    t0,
                    version=self._settings.assistant_orchestrator_version,
                    assumptions=[EXPOSURE_BOUNDARY_NOTE],
                ),
            )

        try:
            summary = self._service.get_exposure_summary(session, agent_input.portfolio_id)
        except PortfolioNotFoundError as exc:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.FAILED,
                status_reason="portfolio_not_found",
                summary=str(exc),
                errors=[str(exc)],
                metadata=_build_metadata(
                    started_at, t0, version=self._settings.assistant_orchestrator_version
                ),
            )
        except Exception as exc:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.FAILED,
                status_reason="portfolio_exposure_error",
                summary=f"Portfolio exposure computation failed: {exc}",
                errors=[f"{type(exc).__name__}: {exc}"],
                metadata=_build_metadata(
                    started_at, t0, version=self._settings.assistant_orchestrator_version
                ),
            )

        evidence_refs: list[EvidenceReference] = []
        top_events_data: list[dict[str, Any]] = []
        for ev in summary.top_exposed_events[:10]:
            ev_id = f"portfolio_{summary.portfolio.id}_event_{ev.event_id}"
            primary_url = ev.evidences[0].canonical_url if ev.evidences else None
            primary_source = (
                ev.evidences[0].source_attribution
                if ev.evidences
                else "FinSentinel Exposure Engine"
            )
            evidence_refs.append(
                EvidenceReference(
                    evidence_id=ev_id,
                    source_type="portfolio_exposure",
                    source_key="finsentinel_portfolio_exposure",
                    source_name=primary_source,
                    title=ev.headline,
                    url=primary_url,
                    timestamp_utc=ev.event_date_utc,
                    excerpt=(
                        f"classification={ev.exposure_classification}, "
                        f"direct_pct={ev.direct_exposure_pct}, "
                        f"sector_pct={ev.sector_exposure_pct}"
                    ),
                    metadata={
                        "event_id": ev.event_id,
                        "event_category": ev.event_category,
                        "direct_holdings": [
                            {
                                "canonical_key": h.canonical_key,
                                "allocation_pct": h.allocation_pct,
                                "matching_rationale": h.matching_rationale,
                            }
                            for h in ev.direct_holdings
                        ],
                        "sector_holdings": [
                            {
                                "canonical_key": h.canonical_key,
                                "allocation_pct": h.allocation_pct,
                                "matching_rationale": h.matching_rationale,
                            }
                            for h in ev.sector_holdings
                        ],
                    },
                )
            )
            top_events_data.append(
                {
                    "evidence_id": ev_id,
                    "event_id": ev.event_id,
                    "event_category": ev.event_category,
                    "headline": ev.headline,
                    "exposure_classification": ev.exposure_classification,
                    "direct_exposure_pct": ev.direct_exposure_pct,
                    "sector_exposure_pct": ev.sector_exposure_pct,
                }
            )

        return AgentOutput(
            agent_name=self.name,
            status=AgentStatus.SUCCESS,
            summary=(
                f"Portfolio '{summary.portfolio.name}' (id={summary.portfolio.id}): "
                f"direct_exposure={summary.direct_exposure_pct}%, "
                f"sector_exposure={summary.sector_exposure_pct}%, "
                f"unique_total={summary.unique_total_exposure_pct}% across "
                f"{summary.direct_event_count} direct and {summary.sector_event_count} events."
            ),
            structured_data={
                "portfolio_id": summary.portfolio.id,
                "portfolio_name": summary.portfolio.name,
                "direct_exposure_pct": summary.direct_exposure_pct,
                "sector_exposure_pct": summary.sector_exposure_pct,
                "unique_total_exposure_pct": summary.unique_total_exposure_pct,
                "direct_event_count": summary.direct_event_count,
                "sector_event_count": summary.sector_event_count,
                "ambiguous_event_count": summary.ambiguous_event_count,
                "unresolved_event_count": summary.unresolved_event_count,
                "sector_breakdown": [s.model_dump(mode="json") for s in summary.sector_breakdown],
                "top_exposed_events": top_events_data,
                "boundary_note": EXPOSURE_BOUNDARY_NOTE,
            },
            evidence_references=evidence_refs,
            metadata=_build_metadata(
                started_at,
                t0,
                version=self._settings.assistant_orchestrator_version,
                assumptions=[EXPOSURE_BOUNDARY_NOTE],
            ),
        )


class PortfolioRiskAgent:
    """Runs deterministic quantitative risk engine ONLY over authorized historical series."""

    name = AgentName.PORTFOLIO_RISK

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        authorized_price_provider: AuthorizedHistoricalPriceProvider | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._provider = authorized_price_provider
        self._portfolios = PortfolioManagementService()
        self._risk_service = PortfolioRiskService(settings=self._settings)

    async def run(self, session: Session, agent_input: AgentInput) -> AgentOutput:
        started_at = datetime.now(UTC)
        t0 = perf_counter()

        if agent_input.portfolio_id is None:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.UNAVAILABLE,
                status_reason="portfolio_id_required",
                summary="Quantitative portfolio risk assessment requires a valid portfolio_id.",
                warnings=["No portfolio_id was provided in the request."],
                metadata=_build_metadata(
                    started_at, t0, version=self._settings.assistant_orchestrator_version
                ),
            )

        try:
            portfolio = self._portfolios.get_portfolio_detail(session, agent_input.portfolio_id)
        except PortfolioNotFoundError as exc:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.FAILED,
                status_reason="portfolio_not_found",
                summary=str(exc),
                errors=[str(exc)],
                metadata=_build_metadata(
                    started_at, t0, version=self._settings.assistant_orchestrator_version
                ),
            )

        if self._provider is None:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.UNAVAILABLE,
                status_reason="authorized_historical_price_data_unavailable",
                summary=(
                    f"Quantitative risk analysis for portfolio '{portfolio.name}' "
                    f"(id={portfolio.id}) is unavailable: no authorized historical price provider "
                    "with verified retention permissions is configured, and synthetic price "
                    "fixtures are strictly prohibited in live assistant requests."
                ),
                structured_data={
                    "portfolio_id": portfolio.id,
                    "portfolio_name": portfolio.name,
                    "holding_count": len(portfolio.holdings),
                    "holdings": [
                        {
                            "canonical_key": h.canonical_key,
                            "ticker": h.ticker,
                            "allocation_pct": h.allocation_pct,
                        }
                        for h in portfolio.holdings
                    ],
                },
                warnings=[
                    "Authorized historical price series are unavailable; VaR, CVaR, volatility, "
                    "covariance, and Sharpe ratio were not computed."
                ],
                metadata=_build_metadata(
                    started_at,
                    t0,
                    version=self._settings.assistant_orchestrator_version,
                    assumptions=[
                        "Never fabricate prices or use synthetic fixtures in live queries."
                    ],
                ),
            )

        # Provider explicitly wired: run async deterministic risk engine.
        exchanges = {h.exchange or "NSE" for h in portfolio.holdings}
        if len(exchanges) != 1:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.FAILED,
                status_reason="mixed_holding_exchanges",
                summary=f"Cannot run risk analysis across mixed exchanges: {sorted(exchanges)}.",
                errors=[f"Mixed exchanges detected: {sorted(exchanges)}"],
                metadata=_build_metadata(
                    started_at, t0, version=self._settings.assistant_orchestrator_version
                ),
            )
        exchange = next(iter(exchanges))
        freq = DataFrequency.DAILY
        try:
            report = await self._risk_service.calculate_from_provider(
                session,
                agent_input.portfolio_id,
                self._provider,
                exchange=exchange,
                frequency=freq,
            )
        except Exception as exc:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.UNAVAILABLE,
                status_reason="authorized_price_provider_unavailable",
                summary=f"Portfolio risk analysis unavailable due to provider error: {exc}",
                warnings=[f"{type(exc).__name__}: {exc}"],
                metadata=_build_metadata(
                    started_at, t0, version=self._settings.assistant_orchestrator_version
                ),
            )

        ev_id = f"portfolio_risk_{report.portfolio_id}"
        return AgentOutput(
            agent_name=self.name,
            status=AgentStatus.SUCCESS,
            summary=(
                f"Portfolio '{report.portfolio_name}' quantitative risk: "
                f"ann_vol={report.portfolio_metrics.annualized_volatility:.4f}, "
                f"ann_ret={report.portfolio_metrics.annualized_return:.4f}, "
                f"max_dd={report.portfolio_metrics.max_drawdown:.4f}, "
                f"VaR={report.portfolio_metrics.historical_var:.4f}."
            ),
            structured_data=report.model_dump(mode="json"),
            evidence_references=[
                EvidenceReference(
                    evidence_id=ev_id,
                    source_type="portfolio_risk",
                    source_key="finsentinel_risk_engine",
                    source_name="FinSentinel Deterministic Quantitative Risk Engine",
                    title=f"Quantitative Risk Report for {report.portfolio_name}",
                    timestamp_utc=report.generated_at_utc,
                    excerpt=report.boundary_note,
                    metadata={
                        "observation_count": report.assumptions.observation_count,
                        "frequency": report.assumptions.frequency,
                        "annualization_factor": report.assumptions.annualization_factor,
                        "risk_free_rate_annual": report.assumptions.risk_free_rate_annual,
                        "var_confidence_level": report.assumptions.var_confidence_level,
                    },
                )
            ],
            warnings=list(report.warnings),
            metadata=_build_metadata(
                started_at,
                t0,
                version=self._settings.assistant_orchestrator_version,
                assumptions=[report.boundary_note],
            ),
        )


class ResponseSynthesisAgent:
    """Synthesizes an evidence-grounded response exclusively from specialist outputs."""

    name = AgentName.RESPONSE_SYNTHESIS

    def __init__(self, llm: LocalLLMClientProtocol, settings: Settings | None = None) -> None:
        self._llm = llm
        self._settings = settings or get_settings()

    async def run(
        self,
        *,
        query: str,
        plan: IntentClassificationPlan,
        specialist_outputs: list[AgentOutput],
        evidence_catalog: list[EvidenceReference],
    ) -> AgentOutput:
        started_at = datetime.now(UTC)
        t0 = perf_counter()

        specialist_briefs = [
            {
                "agent": out.agent_name.value,
                "status": out.status.value,
                "status_reason": out.status_reason,
                "summary": out.summary,
                "structured_data": out.structured_data,
                "warnings": out.warnings,
            }
            for out in specialist_outputs
        ]
        evidence_briefs = [
            {
                "evidence_id": ev.evidence_id,
                "source_type": ev.source_type,
                "source_name": ev.source_name,
                "title": ev.title,
                "url": ev.url,
                "timestamp_utc": ev.timestamp_utc.isoformat() if ev.timestamp_utc else None,
                "excerpt": ev.excerpt,
            }
            for ev in evidence_catalog[:24]
        ]

        system_prompt = (
            "You are the Response Synthesis Agent for FinSentinel.\n"
            "STRICT EVIDENCE RULES:\n"
            "1. Use ONLY the provided specialist outputs and evidence catalog.\n"
            "2. Cite supporting evidence IDs from the evidence catalog in `cited_evidence_ids` "
            "and inline like [evidence_id]. NEVER invent URLs, numbers, or company links.\n"
            "3. Explicitly distinguish: (a) persisted facts/events, (b) FinBERT/RAG model "
            "predictions & scores, (c) deterministic exposure/risk calculations, and "
            "(d) unavailable data or insufficient evidence.\n"
            "4. NEVER issue personalized buy/sell/trade instructions or return guarantees. "
            "If `investment_advice_requested` is true, explicitly refuse personalized buy/sell "
            "advice and discuss only observable research context.\n"
            "5. If specialists returned unavailable/partial/zero evidence, state that explicitly "
            "and DO NOT use general/pre-trained knowledge about any company. Leave "
            "`cited_evidence_ids`, `key_facts`, and `calculations_summary` empty when empty."
        )
        user_payload = {
            "user_query": query,
            "intents": [i.value for i in plan.intents],
            "investment_advice_requested": plan.investment_advice_requested,
            "specialists": specialist_briefs,
            "evidence_catalog": evidence_briefs,
        }

        try:
            payload, llm_metrics = await self._llm.generate_structured(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": json.dumps(user_payload, ensure_ascii=False, default=str),
                    },
                ],
                schema_model=SynthesizedAnswerPayload,
                temperature=0.1,
            )
        except (LLMConnectionError, LLMModelUnavailableError, LLMTimeoutError) as exc:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.UNAVAILABLE,
                status_reason="ollama_unavailable",
                summary=f"Response synthesis unavailable: {exc}",
                errors=[str(exc)],
                metadata=_build_metadata(
                    started_at,
                    t0,
                    model_id=self._llm.model_name,
                    version=self._settings.assistant_orchestrator_version,
                ),
            )
        except LLMOutputValidationError as exc:
            return AgentOutput(
                agent_name=self.name,
                status=AgentStatus.FAILED,
                status_reason="invalid_structured_synthesis_output",
                summary=f"Response synthesis failed validation: {exc}",
                errors=[str(exc)],
                metadata=_build_metadata(
                    started_at,
                    t0,
                    model_id=self._llm.model_name,
                    version=self._settings.assistant_orchestrator_version,
                ),
            )

        return AgentOutput(
            agent_name=self.name,
            status=AgentStatus.SUCCESS,
            summary="Synthesized evidence-grounded multi-agent response via local Ollama.",
            structured_data={
                "synthesis": payload.model_dump(mode="json"),
                "llm_metrics": llm_metrics,
            },
            metadata=_build_metadata(
                started_at,
                t0,
                model_id=self._llm.model_name,
                version=self._settings.assistant_orchestrator_version,
                assumptions=[
                    "Grounded strictly in supplied specialist evidence catalog; zero LLM math."
                ],
            ),
        )
