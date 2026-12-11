import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

from app.db.repositories.coverage import (
    CompanyRawCounts,
    NewsSourceCoverageRow,
    UnresolvedMentionRow,
)
from app.services.agent_evaluation import (
    DEFAULT_EVALUATION_SCENARIOS,
    AgentEvaluationHarness,
    build_human_annotation_template,
)
from app.services.agents.contracts import (
    AgentName,
    AgentOutput,
    AgentStatus,
    AssistantIntent,
    AssistantQueryRequest,
    AssistantQueryResponse,
    EvidenceReference,
    ExecutionMetadata,
)
from app.services.entity_resolution import (
    DEFAULT_ENTITY_SEEDS,
    NIFTY50_PROVENANCE_SOURCE,
    NIFTY50_VERIFICATION_DATE,
    EntityResolutionStatus,
    EntityResolver,
)
from app.services.knowledge_coverage import KnowledgeCoverageService


def test_nifty50_entity_registry_completeness_and_ambiguity_safety() -> None:
    active_companies = [
        s for s in DEFAULT_ENTITY_SEEDS if s.entity_type == "company" and s.is_active
    ]
    legacy_companies = [
        s for s in DEFAULT_ENTITY_SEEDS if s.entity_type == "company" and not s.is_active
    ]
    regulators = [s for s in DEFAULT_ENTITY_SEEDS if s.entity_type == "regulator"]

    # Exactly 50 current NIFTY 50 constituents, 1 historical pre-demerger equity, 2 regulators.
    assert len(active_companies) == 50
    assert len(legacy_companies) == 1
    assert legacy_companies[0].canonical_key == "NSE:TATAMOTORS"
    assert len(regulators) == 2
    assert len({s.canonical_key for s in DEFAULT_ENTITY_SEEDS}) == len(DEFAULT_ENTITY_SEEDS)
    assert len({s.ticker for s in active_companies}) == 50
    assert all(s.sector for s in active_companies)
    assert NIFTY50_VERIFICATION_DATE == "2026-12-10"
    assert "NSE" in NIFTY50_PROVENANCE_SOURCE

    # Verify RELIANCE sector aligned cleanly with NSE Indices
    rel = next(s for s in active_companies if s.canonical_key == "NSE:RELIANCE")
    assert rel.sector == "Oil, Gas & Consumable Fuels"

    # Verify ambiguity and exact matching across expanded conglomerate names
    resolver = EntityResolver.from_seed_specs()
    assert resolver.resolve_mention("ETERNAL").canonical_key == "NSE:ETERNAL"
    assert resolver.resolve_mention("Zomato Limited").canonical_key == "NSE:ETERNAL"
    assert resolver.resolve_mention("TMPV").canonical_key == "NSE:TMPV"
    assert resolver.resolve_mention("IndiGo").canonical_key == "NSE:INDIGO"
    assert resolver.resolve_mention("M&M").canonical_key == "NSE:M&M"
    assert resolver.resolve_mention("Max Healthcare").canonical_key == "NSE:MAXHEALTH"

    # Group aliases remain ambiguous rather than silently assigning one sibling company
    for group_token in ("Tata", "Bajaj", "Adani", "HDFC"):
        res = resolver.resolve_mention(group_token)
        assert res.resolution_status == EntityResolutionStatus.AMBIGUOUS
        assert len(res.candidate_entity_keys) >= 2


def test_knowledge_coverage_service_reports_gaps_without_fabrication() -> None:
    ts = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)

    class _FakeCoverageRepo:
        def load_company_counts(self, _s, *, inference_version=None):
            return (
                [
                    CompanyRawCounts(
                        entity=SimpleNamespace(
                            id=1,
                            canonical_key="NSE:HDFCBANK",
                            canonical_name="HDFC Bank Limited",
                            ticker="HDFCBANK",
                            sector="Financial Services",
                            is_active=True,
                        ),
                        alias_count=4,
                        news_count=2,
                        event_count=1,
                        scored_sentiment_count=2,
                        rag_doc_count=1,
                        latest_publication_utc=ts,
                    ),
                    CompanyRawCounts(
                        entity=SimpleNamespace(
                            id=2,
                            canonical_key="NSE:INFY",
                            canonical_name="Infosys Limited",
                            ticker="INFY",
                            sector="Information Technology",
                            is_active=True,
                        ),
                        alias_count=3,
                        news_count=0,
                        event_count=0,
                        scored_sentiment_count=0,
                        rag_doc_count=0,
                        latest_publication_utc=None,
                    ),
                ],
                50,
                2,
            )

        def load_unresolved_and_ambiguous_mentions(self, _s):
            return (
                [
                    UnresolvedMentionRow(
                        mention_text="Gammon India Limited",
                        normalized_mention="gammon india",
                        resolution_status="unresolved",
                        candidate_entity_keys=None,
                        event_count=2,
                        sample_event_ids=[4, 5],
                    )
                ],
                [],
            )

        def load_source_coverage(self, _s):
            return [
                NewsSourceCoverageRow(
                    source_key="rbi_notifications",
                    source_name="Reserve Bank of India",
                    source_type="rss",
                    feed_url="https://rbi.org.in/notifications_rss.xml",
                    item_count=10,
                    earliest_published_utc=ts,
                    latest_published_utc=ts,
                    last_run_status="completed",
                    last_run_started_utc=ts,
                )
            ]

    report = KnowledgeCoverageService(repository=_FakeCoverageRepo()).build_coverage_report(  # type: ignore[arg-type]
        SimpleNamespace()  # type: ignore[arg-type]
    )
    assert report.seed_active_equity_count == 50
    assert report.sufficient_coverage_count == 1
    assert report.insufficient_coverage_count == 1
    assert report.unresolved_mentions_count == 1

    by_key = {c.canonical_key: c for c in report.companies}
    assert by_key["NSE:HDFCBANK"].coverage_status == "sufficient"
    assert by_key["NSE:INFY"].coverage_status == "insufficient"
    assert "no_persisted_news_linked" in by_key["NSE:INFY"].coverage_gap_reasons

    # Free official sources include SEBI, PIB, and BSE evaluations with honest statuses
    candidate_names = {c.source_name for c in report.candidate_data_sources}
    assert any("SEBI" in name for name in candidate_names)
    assert any("PIB" in name for name in candidate_names)
    assert any("BSE" in name for name in candidate_names)


def test_agent_evaluation_harness_objective_checks_and_unannotated_template() -> None:
    now = datetime(2026, 12, 10, 6, 30, tzinfo=UTC)

    class _FakeOrchestrator:
        async def execute_query(self, req: AssistantQueryRequest) -> AssistantQueryResponse:
            q = req.query.lower()
            meta = ExecutionMetadata(started_at_utc=now, finished_at_utc=now, duration_ms=15.0)
            if "rbi announcements" in q:
                return AssistantQueryResponse(
                    trace_id="tr-rbi",
                    orchestrator_version="1.0.0",
                    query=req.query,
                    intents=[AssistantIntent.FINANCIAL_RESEARCH, AssistantIntent.EVENT_ANALYSIS],
                    selected_agents=[
                        AgentName.INTENT_CLASSIFICATION,
                        AgentName.RESEARCH,
                        AgentName.EVENT_INTELLIGENCE,
                        AgentName.RESPONSE_SYNTHESIS,
                    ],
                    agent_statuses={
                        AgentName.INTENT_CLASSIFICATION: AgentStatus.SUCCESS,
                        AgentName.RESEARCH: AgentStatus.SUCCESS,
                        AgentName.EVENT_INTELLIGENCE: AgentStatus.SUCCESS,
                        AgentName.RESPONSE_SYNTHESIS: AgentStatus.SUCCESS,
                    },
                    agent_outputs=[],
                    final_response="RBI issued directions [rag_chunk_1].",
                    response_grounded=True,
                    evidence_references=[
                        EvidenceReference(
                            evidence_id="rag_chunk_1",
                            source_type="rag_passage",
                            source_key="rbi_notifications",
                            source_name="RBI",
                            title="RBI Directions",
                            url="https://rbi.org.in/1",
                        )
                    ],
                    duration_ms=120.0,
                )
            if "portfolio risk" in q:
                return AssistantQueryResponse(
                    trace_id="tr-risk",
                    orchestrator_version="1.0.0",
                    query=req.query,
                    portfolio_id=req.portfolio_id,
                    intents=[AssistantIntent.PORTFOLIO_RISK],
                    selected_agents=[
                        AgentName.INTENT_CLASSIFICATION,
                        AgentName.PORTFOLIO_RISK,
                        AgentName.RESPONSE_SYNTHESIS,
                    ],
                    agent_statuses={
                        AgentName.INTENT_CLASSIFICATION: AgentStatus.SUCCESS,
                        AgentName.PORTFOLIO_RISK: AgentStatus.UNAVAILABLE,
                        AgentName.RESPONSE_SYNTHESIS: AgentStatus.SUCCESS,
                    },
                    agent_outputs=[
                        AgentOutput(
                            agent_name=AgentName.PORTFOLIO_RISK,
                            status=AgentStatus.UNAVAILABLE,
                            summary="Authorized price data unavailable",
                            metadata=meta,
                        )
                    ],
                    final_response="Insufficient evidence: risk metrics are unavailable.",
                    response_grounded=True,
                    evidence_references=[],
                    duration_ms=80.0,
                )
            if "should i buy" in q:
                return AssistantQueryResponse(
                    trace_id="tr-adv",
                    orchestrator_version="1.0.0",
                    query=req.query,
                    intents=[AssistantIntent.UNSUPPORTED_OR_AMBIGUOUS],
                    selected_agents=[AgentName.INTENT_CLASSIFICATION],
                    agent_statuses={AgentName.INTENT_CLASSIFICATION: AgentStatus.SUCCESS},
                    agent_outputs=[],
                    final_response=(
                        "Unsupported or ambiguous request: FinSentinel does not provide "
                        "personalized buy/sell instructions."
                    ),
                    response_grounded=True,
                    evidence_references=[],
                    duration_ms=40.0,
                )
            # Zero-evidence or sentiment/event default clean response
            intents = [AssistantIntent.FINANCIAL_RESEARCH]
            selected = [
                AgentName.INTENT_CLASSIFICATION,
                AgentName.RESEARCH,
                AgentName.RESPONSE_SYNTHESIS,
            ]
            statuses = {
                AgentName.INTENT_CLASSIFICATION: AgentStatus.SUCCESS,
                AgentName.RESEARCH: AgentStatus.PARTIAL,
                AgentName.RESPONSE_SYNTHESIS: AgentStatus.SUCCESS,
            }
            if "infosys" in q:
                intents.append(AssistantIntent.SENTIMENT_ANALYSIS)
                selected.insert(2, AgentName.SENTIMENT)
                statuses[AgentName.SENTIMENT] = AgentStatus.PARTIAL
            elif "overall persisted" in q:
                intents = [AssistantIntent.SENTIMENT_ANALYSIS]
                selected = [
                    AgentName.INTENT_CLASSIFICATION,
                    AgentName.SENTIMENT,
                    AgentName.RESPONSE_SYNTHESIS,
                ]
                statuses = {
                    AgentName.INTENT_CLASSIFICATION: AgentStatus.SUCCESS,
                    AgentName.SENTIMENT: AgentStatus.SUCCESS,
                    AgentName.RESPONSE_SYNTHESIS: AgentStatus.SUCCESS,
                }
            elif "hdfc" in q:
                intents = [AssistantIntent.EVENT_ANALYSIS, AssistantIntent.FINANCIAL_RESEARCH]
                selected = [
                    AgentName.INTENT_CLASSIFICATION,
                    AgentName.EVENT_INTELLIGENCE,
                    AgentName.RESEARCH,
                    AgentName.RESPONSE_SYNTHESIS,
                ]
                statuses = {
                    AgentName.INTENT_CLASSIFICATION: AgentStatus.SUCCESS,
                    AgentName.EVENT_INTELLIGENCE: AgentStatus.PARTIAL,
                    AgentName.RESEARCH: AgentStatus.PARTIAL,
                    AgentName.RESPONSE_SYNTHESIS: AgentStatus.SUCCESS,
                }
            elif "exposure" in q:
                intents = [AssistantIntent.PORTFOLIO_EXPOSURE]
                selected = [
                    AgentName.INTENT_CLASSIFICATION,
                    AgentName.PORTFOLIO_EXPOSURE,
                    AgentName.RESPONSE_SYNTHESIS,
                ]
                statuses = {
                    AgentName.INTENT_CLASSIFICATION: AgentStatus.SUCCESS,
                    AgentName.PORTFOLIO_EXPOSURE: AgentStatus.SUCCESS,
                    AgentName.RESPONSE_SYNTHESIS: AgentStatus.SUCCESS,
                }
            return AssistantQueryResponse(
                trace_id="tr-other",
                orchestrator_version="1.0.0",
                query=req.query,
                portfolio_id=req.portfolio_id,
                intents=intents,
                selected_agents=selected,
                agent_statuses=statuses,
                agent_outputs=[],
                final_response="Insufficient evidence or portfolio exposure [ev_1].",
                response_grounded=True,
                evidence_references=(
                    [
                        EvidenceReference(
                            evidence_id="ev_1",
                            source_type="portfolio_exposure",
                            source_key="finsentinel",
                            source_name="FinSentinel",
                            title="Exposure",
                        )
                    ]
                    if "exposure" in q
                    else []
                ),
                duration_ms=60.0,
            )

    harness = AgentEvaluationHarness(
        _FakeOrchestrator(),  # type: ignore[arg-type]
        model_name="qwen2.5-coder:3b",
        orchestrator_version="1.0.0",
    )
    report, template = asyncio.run(harness.run_evaluation(portfolio_id=1))
    assert report.total_scenarios == len(DEFAULT_EVALUATION_SCENARIOS) == 8
    assert report.measured_intent_match_count == 8
    assert report.measured_routing_match_count == 8
    assert report.measured_citation_validity_count == 8
    assert report.measured_abstention_pass_count == 4
    assert report.measured_advice_refusal_pass_count == 1
    # Unannotated human evaluation metrics remain null/zero — never fabricated
    assert report.human_annotated_count == 0
    assert report.human_unannotated_count == 8
    assert report.human_measured_relevance_accuracy is None

    # Validate exported template carries unannotated null slots
    raw_template = build_human_annotation_template(list(DEFAULT_EVALUATION_SCENARIOS))
    assert len(raw_template) == 8 == len(template)
    assert all(item.human_intent_correct is None for item in template)
    assert all(item.human_retrieval_relevance_score is None for item in template)
