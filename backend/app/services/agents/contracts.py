from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class AgentStatus(StrEnum):
    """Explicit outcome status reported by every specialist and orchestrator step."""

    SUCCESS = "success"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"


class AssistantIntent(StrEnum):
    """Allowlisted financial analysis intents recognized by the orchestrator."""

    FINANCIAL_RESEARCH = "financial_research"
    EVENT_ANALYSIS = "event_analysis"
    SENTIMENT_ANALYSIS = "sentiment_analysis"
    PORTFOLIO_EXPOSURE = "portfolio_exposure"
    PORTFOLIO_RISK = "portfolio_risk"
    UNSUPPORTED_OR_AMBIGUOUS = "unsupported_or_ambiguous"


class AgentName(StrEnum):
    """Allowlisted specialist and coordinator agent identifiers (no arbitrary calls)."""

    INTENT_CLASSIFICATION = "intent_classification"
    RESEARCH = "research"
    EVENT_INTELLIGENCE = "event_intelligence"
    SENTIMENT = "sentiment"
    PORTFOLIO_EXPOSURE = "portfolio_exposure"
    PORTFOLIO_RISK = "portfolio_risk"
    RESPONSE_SYNTHESIS = "response_synthesis"


class EvidenceReference(BaseModel):
    """Traceable source reference preserving URLs, timestamps, and model provenance."""

    evidence_id: str = Field(min_length=1, max_length=128)
    source_type: str = Field(min_length=1, max_length=64)
    source_key: str = Field(min_length=1, max_length=80)
    source_name: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=500)
    url: str | None = None
    timestamp_utc: datetime | None = None
    excerpt: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ExecutionMetadata(BaseModel):
    """Execution timing, model provenance, and explicit assumptions for one agent step."""

    started_at_utc: datetime
    finished_at_utc: datetime
    duration_ms: float = Field(ge=0.0)
    model_id: str | None = None
    model_revision: str | None = None
    version: str | None = None
    assumptions: list[str] = Field(default_factory=list)


class IntentClassificationPlan(BaseModel):
    """Structured plan emitted by IntentClassificationAgent via Pydantic JSON schema."""

    intents: list[AssistantIntent] = Field(min_length=1)
    is_ambiguous_or_unsupported: bool = False
    unsupported_reason: str | None = None
    company_or_entity_filter: str | None = Field(default=None, max_length=120)
    event_category_filter: str | None = Field(default=None, max_length=64)
    source_key_filter: str | None = Field(default=None, max_length=64)
    requires_portfolio: bool = False
    investment_advice_requested: bool = False
    reasoning_summary: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def _normalize_plan(self) -> "IntentClassificationPlan":
        deduped = list(dict.fromkeys(self.intents))
        if (
            self.is_ambiguous_or_unsupported
            and AssistantIntent.UNSUPPORTED_OR_AMBIGUOUS not in deduped
        ):
            deduped = [AssistantIntent.UNSUPPORTED_OR_AMBIGUOUS]
        self.intents = deduped
        if (
            AssistantIntent.PORTFOLIO_EXPOSURE in deduped
            or AssistantIntent.PORTFOLIO_RISK in deduped
        ):
            self.requires_portfolio = True
        return self


class AgentInput(BaseModel):
    """Standardized input passed to any specialist agent inside the orchestrator."""

    trace_id: str
    query: str = Field(min_length=1, max_length=1200)
    portfolio_id: int | None = None
    context: dict[str, Any] = Field(default_factory=dict)
    plan: IntentClassificationPlan | None = None
    company_filter: str | None = None
    event_category_filter: str | None = None
    source_key_filter: str | None = None


class AgentOutput(BaseModel):
    """Standardized result produced by every specialist agent."""

    agent_name: AgentName
    status: AgentStatus
    summary: str
    structured_data: dict[str, Any] = Field(default_factory=dict)
    evidence_references: list[EvidenceReference] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    metadata: ExecutionMetadata
    status_reason: str | None = None


class SynthesizedAnswerPayload(BaseModel):
    """Structured evidence-grounded synthesis schema validated from local Ollama."""

    answer: str = Field(min_length=1)
    cited_evidence_ids: list[str] = Field(default_factory=list)
    key_facts: list[str] = Field(default_factory=list)
    model_predictions_and_scores: list[str] = Field(default_factory=list)
    calculations_summary: list[str] = Field(default_factory=list)
    uncertainty_and_insufficient_evidence: list[str] = Field(default_factory=list)


class AssistantQueryRequest(BaseModel):
    """API request body for POST /api/v1/assistant/query."""

    query: str = Field(min_length=1, max_length=1200)
    portfolio_id: int | None = Field(default=None, ge=1)
    context: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_non_empty_query(self) -> "AssistantQueryRequest":
        cleaned = self.query.strip()
        if not cleaned:
            raise ValueError("query cannot be empty or whitespace.")
        self.query = cleaned
        return self


class AssistantQueryResponse(BaseModel):
    """Full orchestrated assistant response with statuses, evidence, and execution trace."""

    trace_id: str
    orchestrator_version: str
    query: str
    portfolio_id: int | None = None
    intents: list[AssistantIntent]
    selected_agents: list[AgentName]
    agent_statuses: dict[AgentName, AgentStatus]
    agent_outputs: list[AgentOutput]
    final_response: str
    response_grounded: bool
    evidence_references: list[EvidenceReference]
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    duration_ms: float = Field(ge=0.0)
    created_at_utc: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RegisteredAgentInfo(BaseModel):
    """Public metadata for one allowlisted agent in the orchestrator registry."""

    agent_name: AgentName
    role: str
    uses_llm: bool
    persists_data: bool = False


class AssistantCapabilitiesResponse(BaseModel):
    """Assistant runtime capability check showing local Ollama status & registered agents."""

    orchestrator_version: str
    ollama_reachable: bool
    ollama_base_url: str
    configured_model: str
    configured_model_installed: bool
    installed_models: list[str] = Field(default_factory=list)
    ollama_error: str | None = None
    registered_agents: list[RegisteredAgentInfo]
    notes: list[str] = Field(default_factory=list)
