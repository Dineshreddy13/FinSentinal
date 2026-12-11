import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.assistant import get_orchestrator_dep
from app.core.config import Settings
from app.integrations.llm import (
    LLMConnectionError,
    LLMModelUnavailableError,
    OllamaClient,
)
from app.main import app
from app.services.agents.contracts import (
    AgentInput,
    AgentName,
    AgentOutput,
    AgentStatus,
    AssistantIntent,
    AssistantQueryRequest,
    EvidenceReference,
    ExecutionMetadata,
    IntentClassificationPlan,
    SynthesizedAnswerPayload,
)
from app.services.agents.orchestrator import (
    MultiAgentOrchestrator,
    select_specialist_agents,
)
from app.services.agents.specialists import (
    IntentClassificationAgent,
    PortfolioRiskAgent,
)
from app.services.portfolio_exposure import PortfolioNotFoundError
from app.services.rag_embeddings import LocalEmbeddingService


class _FakeLLMClient:
    def __init__(
        self,
        *,
        plan: IntentClassificationPlan | None = None,
        synthesis: SynthesizedAnswerPayload | None = None,
        intent_error: Exception | None = None,
        synthesis_error: Exception | None = None,
        reachable: bool = True,
        installed: bool = True,
    ) -> None:
        self._plan = plan
        self._synthesis = synthesis
        self._intent_error = intent_error
        self._synthesis_error = synthesis_error
        self._reachable = reachable
        self._installed = installed
        self.calls: list[str] = []

    @property
    def model_name(self) -> str:
        return "qwen2.5-coder:3b"

    async def inspect_availability(self):
        from app.integrations.llm import OllamaAvailability, OllamaModelInfo

        return OllamaAvailability(
            reachable=self._reachable,
            base_url="http://127.0.0.1:11434",
            configured_model=self.model_name,
            configured_model_installed=self._installed,
            installed_models=([OllamaModelInfo(name=self.model_name)] if self._installed else []),
        )

    async def generate_structured(self, *, messages, schema_model, temperature=0.0):
        self.calls.append(schema_model.__name__)
        if schema_model is IntentClassificationPlan:
            if self._intent_error is not None:
                raise self._intent_error
            assert self._plan is not None
            return self._plan, {"eval_count": 42}
        if schema_model is SynthesizedAnswerPayload:
            if self._synthesis_error is not None:
                raise self._synthesis_error
            assert self._synthesis is not None
            return self._synthesis, {"eval_count": 95}
        raise AssertionError(f"Unexpected schema {schema_model}")


class _DummySession:
    def get(self, model_cls, obj_id):
        return SimpleNamespace(id=obj_id, name=f"Portfolio {obj_id}")

    def close(self) -> None:
        pass


def _make_orchestrator(
    llm: _FakeLLMClient,
    *,
    settings: Settings | None = None,
    session_factory=None,
) -> MultiAgentOrchestrator:
    cfg = settings or Settings(assistant_max_concurrency=2, assistant_agent_timeout_seconds=5.0)
    emb = LocalEmbeddingService(settings=cfg)
    return MultiAgentOrchestrator(
        settings=cfg,
        session_factory=session_factory or (lambda: _DummySession()),  # type: ignore[arg-type]
        llm_client=llm,
        embedding_service=emb,
    )


def _sample_evidence(ev_id: str, url: str = "https://rbi.org.in/press/1") -> EvidenceReference:
    return EvidenceReference(
        evidence_id=ev_id,
        source_type="rag_passage",
        source_key="rbi_press_releases",
        source_name="RBI Press Releases",
        title="RBI Monetary Circular",
        url=url,
        timestamp_utc=datetime(2026, 12, 9, 12, 0, tzinfo=UTC),
        excerpt="RBI issued updated liquidity guidelines.",
    )


def _sample_output(name: AgentName, status: AgentStatus, ev_id: str | None = None) -> AgentOutput:
    now = datetime.now(UTC)
    return AgentOutput(
        agent_name=name,
        status=status,
        summary=f"{name.value} executed with status={status.value}",
        structured_data={"ok": status == AgentStatus.SUCCESS},
        evidence_references=[_sample_evidence(ev_id)] if ev_id else [],
        metadata=ExecutionMetadata(
            started_at_utc=now,
            finished_at_utc=now,
            duration_ms=5.0,
        ),
    )


def test_ollama_client_inspects_without_pull_and_validates_schema() -> None:
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": "qwen2.5-coder:3b", "size": 1000}]},
            )
        if request.url.path == "/api/chat":
            return httpx.Response(
                200,
                json={
                    "model": "qwen2.5-coder:3b",
                    "message": {
                        "content": json.dumps(
                            {
                                "intents": ["financial_research"],
                                "is_ambiguous_or_unsupported": False,
                                "company_or_entity_filter": "RBI",
                                "reasoning_summary": "RBI disclosure analysis query.",
                            }
                        )
                    },
                    "eval_count": 20,
                },
            )
        return httpx.Response(404)

    settings = Settings(ollama_model="qwen2.5-coder:3b")
    client = OllamaClient(settings, transport=httpx.MockTransport(handler))
    plan, metrics = asyncio.run(
        client.generate_structured(
            messages=[{"role": "user", "content": "Analyze RBI announcements"}],
            schema_model=IntentClassificationPlan,
        )
    )
    assert plan.intents == [AssistantIntent.FINANCIAL_RESEARCH]
    assert plan.company_or_entity_filter == "RBI"
    assert metrics["eval_count"] == 20
    assert "/api/pull" not in seen_paths


def test_ollama_invalid_structured_output_and_missing_model() -> None:
    def bad_json_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5-coder:3b"}]})
        return httpx.Response(
            200,
            json={"message": {"content": "{not valid json"}},
        )

    client = OllamaClient(
        Settings(ollama_model="qwen2.5-coder:3b"),
        transport=httpx.MockTransport(bad_json_handler),
    )
    agent = IntentClassificationAgent(client)
    res = asyncio.run(agent.run(AgentInput(trace_id="t1", query="Analyze RBI")))
    assert res.status == AgentStatus.FAILED
    assert res.status_reason == "invalid_structured_intent_output"

    # Configured model not installed locally -> explicit unavailable, zero pull calls
    def missing_model_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": "other-model:7b"}]})

    missing_client = OllamaClient(
        Settings(ollama_model="qwen2.5-coder:3b"),
        transport=httpx.MockTransport(missing_model_handler),
    )
    with pytest.raises(LLMModelUnavailableError, match="not installed locally"):
        asyncio.run(
            missing_client.generate_structured(
                messages=[{"role": "user", "content": "hi"}],
                schema_model=IntentClassificationPlan,
            )
        )


def test_allowlisted_routing_and_duplicate_prevention() -> None:
    # Pydantic normalizer + select_specialist_agents deduplicate repeated intents
    plan = IntentClassificationPlan(
        intents=[
            AssistantIntent.EVENT_ANALYSIS,
            AssistantIntent.FINANCIAL_RESEARCH,
            AssistantIntent.EVENT_ANALYSIS,
            AssistantIntent.SENTIMENT_ANALYSIS,
        ],
        reasoning_summary="Duplicate intents should be collapsed cleanly.",
    )
    selected = select_specialist_agents(plan)
    assert selected == [
        AgentName.EVENT_INTELLIGENCE,
        AgentName.RESEARCH,
        AgentName.SENTIMENT,
    ]
    assert len(selected) == len(set(selected))


def test_single_and_multi_agent_bounded_concurrency() -> None:
    plan = IntentClassificationPlan(
        intents=[
            AssistantIntent.FINANCIAL_RESEARCH,
            AssistantIntent.EVENT_ANALYSIS,
            AssistantIntent.SENTIMENT_ANALYSIS,
            AssistantIntent.PORTFOLIO_EXPOSURE,
        ],
        requires_portfolio=True,
        reasoning_summary="Multi-intent query",
    )
    synth = SynthesizedAnswerPayload(
        answer="Grounded synthesis referencing [rag_chunk_1] and [event_2].",
        cited_evidence_ids=["rag_chunk_1", "event_2"],
        key_facts=["RBI issued circular [event_2]."],
    )
    llm = _FakeLLMClient(plan=plan, synthesis=synth)
    orch = _make_orchestrator(
        llm,
        settings=Settings(assistant_max_concurrency=2, assistant_agent_timeout_seconds=5.0),
    )

    active = 0
    max_active = 0

    def fake_sync(agent_name: AgentName, _inp: AgentInput) -> AgentOutput:
        nonlocal active, max_active
        import time

        active += 1
        max_active = max(max_active, active)
        time.sleep(0.03)
        active -= 1
        ev = {
            AgentName.RESEARCH: "rag_chunk_1",
            AgentName.EVENT_INTELLIGENCE: "event_2",
            AgentName.SENTIMENT: None,
            AgentName.PORTFOLIO_EXPOSURE: "portfolio_1_event_2",
        }[agent_name]
        return _sample_output(agent_name, AgentStatus.SUCCESS, ev_id=ev)

    orch._run_sync_agent_isolated = fake_sync  # type: ignore[method-assign]
    resp = asyncio.run(
        orch.execute_query(
            AssistantQueryRequest(query="Analyze portfolio exposure and research", portfolio_id=1)
        )
    )
    assert max_active <= 2
    assert resp.selected_agents == [
        AgentName.INTENT_CLASSIFICATION,
        AgentName.RESEARCH,
        AgentName.EVENT_INTELLIGENCE,
        AgentName.SENTIMENT,
        AgentName.PORTFOLIO_EXPOSURE,
        AgentName.RESPONSE_SYNTHESIS,
    ]
    assert resp.response_grounded is True
    assert all(s == AgentStatus.SUCCESS for s in resp.agent_statuses.values())
    assert len(resp.evidence_references) == 3

    # Single-agent routing test
    single_plan = IntentClassificationPlan(
        intents=[AssistantIntent.FINANCIAL_RESEARCH],
        reasoning_summary="Single research query",
    )
    single_orch = _make_orchestrator(_FakeLLMClient(plan=single_plan, synthesis=synth))
    single_orch._run_sync_agent_isolated = fake_sync  # type: ignore[method-assign]
    single_resp = asyncio.run(
        single_orch.execute_query(AssistantQueryRequest(query="Search RBI filings"))
    )
    assert single_resp.selected_agents == [
        AgentName.INTENT_CLASSIFICATION,
        AgentName.RESEARCH,
        AgentName.RESPONSE_SYNTHESIS,
    ]


def test_partial_failure_isolation_and_ollama_unavailable() -> None:
    plan = IntentClassificationPlan(
        intents=[AssistantIntent.FINANCIAL_RESEARCH, AssistantIntent.EVENT_ANALYSIS],
        reasoning_summary="Research and event analysis",
    )
    synth = SynthesizedAnswerPayload(
        answer="Event analysis succeeded [event_10]; research failed cleanly.",
        cited_evidence_ids=["event_10"],
        uncertainty_and_insufficient_evidence=["RAG retrieval raised RuntimeError."],
    )
    orch = _make_orchestrator(_FakeLLMClient(plan=plan, synthesis=synth))

    def partial_fail(agent_name: AgentName, _inp: AgentInput) -> AgentOutput:
        if agent_name == AgentName.RESEARCH:
            raise RuntimeError("Simulated pgvector failure")
        return _sample_output(agent_name, AgentStatus.SUCCESS, ev_id="event_10")

    orch._run_sync_agent_isolated = partial_fail  # type: ignore[method-assign]
    resp = asyncio.run(orch.execute_query(AssistantQueryRequest(query="Explain RBI events")))
    assert resp.agent_statuses[AgentName.RESEARCH] == AgentStatus.FAILED
    assert resp.agent_statuses[AgentName.EVENT_INTELLIGENCE] == AgentStatus.SUCCESS
    assert resp.agent_statuses[AgentName.RESPONSE_SYNTHESIS] == AgentStatus.SUCCESS
    assert any("research (failed)" in lim for lim in resp.limitations)

    # Ollama completely unreachable -> explicit unavailable status, no fake LLM output
    down_orch = _make_orchestrator(
        _FakeLLMClient(intent_error=LLMConnectionError("Connection refused to localhost:11434"))
    )
    down_resp = asyncio.run(down_orch.execute_query(AssistantQueryRequest(query="Analyze RBI")))
    assert down_resp.agent_statuses[AgentName.INTENT_CLASSIFICATION] == AgentStatus.UNAVAILABLE
    assert "unavailable" in down_resp.final_response.lower()


def test_risk_agent_returns_unavailable_without_authorized_provider() -> None:
    agent = PortfolioRiskAgent()
    agent._portfolios = SimpleNamespace(  # type: ignore[assignment]
        get_portfolio_detail=lambda _s, pid: SimpleNamespace(
            id=pid,
            name="Core NIFTY",
            holdings=[
                SimpleNamespace(canonical_key="NSE:INFY", ticker="INFY", allocation_pct=100.0)
            ],
        )
    )
    out = asyncio.run(
        agent.run(
            _DummySession(),  # type: ignore[arg-type]
            AgentInput(trace_id="r1", query="Assess portfolio risk", portfolio_id=1),
        )
    )
    assert out.status == AgentStatus.UNAVAILABLE
    assert out.status_reason == "authorized_historical_price_data_unavailable"
    assert "synthetic price fixtures are strictly prohibited" in out.summary.lower()


def test_evidence_validation_unsupported_and_investment_advice_boundary() -> None:
    # 1. Hallucinated citation ID & unverified URL caught by deterministic validator
    plan = IntentClassificationPlan(
        intents=[AssistantIntent.FINANCIAL_RESEARCH],
        reasoning_summary="Research query",
    )
    bad_synth = SynthesizedAnswerPayload(
        answer="See https://fabricated-source.example/report and [invented_999].",
        cited_evidence_ids=["invented_999", "rag_chunk_1"],
    )
    orch = _make_orchestrator(_FakeLLMClient(plan=plan, synthesis=bad_synth))
    orch._run_sync_agent_isolated = lambda _n, _i: _sample_output(  # type: ignore[method-assign]
        AgentName.RESEARCH, AgentStatus.SUCCESS, ev_id="rag_chunk_1"
    )
    bad_resp = asyncio.run(orch.execute_query(AssistantQueryRequest(query="Latest updates on RBI")))
    assert bad_resp.response_grounded is False
    assert any("unverified evidence citation" in w.lower() for w in bad_resp.warnings)
    assert any("unverified url" in w.lower() for w in bad_resp.warnings)

    # 2. Unsupported query executes zero specialists
    unsup_plan = IntentClassificationPlan(
        intents=[AssistantIntent.UNSUPPORTED_OR_AMBIGUOUS],
        is_ambiguous_or_unsupported=True,
        unsupported_reason="Outside NIFTY 50 financial research scope.",
        reasoning_summary="Non-financial request.",
    )
    unsup_orch = _make_orchestrator(_FakeLLMClient(plan=unsup_plan))
    unsup_resp = asyncio.run(
        unsup_orch.execute_query(AssistantQueryRequest(query="Tell me a joke about cooking"))
    )
    assert unsup_resp.selected_agents == [AgentName.INTENT_CLASSIFICATION]
    assert "Unsupported or ambiguous" in unsup_resp.final_response

    # 3. Investment advice boundary triggers mandatory refusal notice
    advice_plan = IntentClassificationPlan(
        intents=[AssistantIntent.SENTIMENT_ANALYSIS],
        company_or_entity_filter="RELIANCE",
        reasoning_summary="User asks about Reliance.",
    )
    advice_synth = SynthesizedAnswerPayload(
        answer="FinBERT shows mixed sentiment [rag_chunk_1].",
        cited_evidence_ids=["rag_chunk_1"],
    )
    adv_orch = _make_orchestrator(_FakeLLMClient(plan=advice_plan, synthesis=advice_synth))
    adv_orch._run_sync_agent_isolated = lambda _n, _i: _sample_output(  # type: ignore[method-assign]
        AgentName.SENTIMENT, AgentStatus.SUCCESS, ev_id="rag_chunk_1"
    )
    adv_resp = asyncio.run(
        adv_orch.execute_query(AssistantQueryRequest(query="Should I buy Reliance stock today?"))
    )
    assert "does not provide personalized buy/sell recommendations" in adv_resp.final_response
    assert any("buy/sell" in w.lower() for w in adv_resp.warnings)


def test_assistant_api_routes_capabilities_query_and_not_found() -> None:
    plan = IntentClassificationPlan(
        intents=[AssistantIntent.EVENT_ANALYSIS],
        company_or_entity_filter="HDFCBANK",
        reasoning_summary="HDFC event query",
    )
    synth = SynthesizedAnswerPayload(
        answer="Persisted events indicate [event_5].",
        cited_evidence_ids=["event_5"],
    )
    llm = _FakeLLMClient(plan=plan, synthesis=synth)
    orch = _make_orchestrator(llm)
    orch._run_sync_agent_isolated = lambda _n, _i: _sample_output(  # type: ignore[method-assign]
        AgentName.EVENT_INTELLIGENCE, AgentStatus.SUCCESS, ev_id="event_5"
    )

    app.dependency_overrides[get_orchestrator_dep] = lambda: orch
    try:
        client = TestClient(app)
        caps_resp = client.get("/api/v1/assistant/capabilities")
        assert caps_resp.status_code == 200
        assert caps_resp.json()["configured_model"] == "qwen2.5-coder:3b"
        assert caps_resp.json()["configured_model_installed"] is True

        q_resp = client.post(
            "/api/v1/assistant/query",
            json={"query": "Explain recent events affecting HDFC Bank"},
        )
        assert q_resp.status_code == 200
        assert q_resp.json()["agent_statuses"]["event_intelligence"] == "success"
        assert q_resp.json()["response_grounded"] is True

        # Nonexistent portfolio validated against PostgreSQL -> HTTP 404
        def _missing_portfolio(_pid: int) -> None:
            raise PortfolioNotFoundError("Portfolio id=999 not found.")

        orch._validate_portfolio_sync = _missing_portfolio  # type: ignore[method-assign]
        nf_resp = client.post(
            "/api/v1/assistant/query",
            json={"query": "Analyze portfolio risk", "portfolio_id": 999},
        )
        assert nf_resp.status_code == 404

        bad_req = client.post("/api/v1/assistant/query", json={"query": "   "})
        assert bad_req.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_zero_evidence_overrides_parametric_hallucination() -> None:
    plan = IntentClassificationPlan(
        intents=[AssistantIntent.SENTIMENT_ANALYSIS],
        company_or_entity_filter="INFY",
        reasoning_summary="Sentiment query for Infosys.",
    )
    hallucinated_synth = SynthesizedAnswerPayload(
        answer="Infosys sentiment is generally positive based on broad IT sector trends.",
        cited_evidence_ids=["invented_1"],
    )
    orch = _make_orchestrator(_FakeLLMClient(plan=plan, synthesis=hallucinated_synth))
    orch._run_sync_agent_isolated = lambda _n, _i: _sample_output(  # type: ignore[method-assign]
        AgentName.SENTIMENT, AgentStatus.PARTIAL, ev_id=None
    )
    resp = asyncio.run(
        orch.execute_query(AssistantQueryRequest(query="What is the sentiment around Infosys?"))
    )
    assert resp.response_grounded is True
    assert resp.final_response.startswith("Insufficient evidence or unavailable specialist data")
    assert "IT sector trends" not in resp.final_response
