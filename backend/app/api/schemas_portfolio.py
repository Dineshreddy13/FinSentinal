from datetime import datetime

from pydantic import BaseModel, Field

ALLOCATION_TARGET_PCT = 100.0
ALLOCATION_TOLERANCE_PCT = 0.01


class CanonicalEntityOption(BaseModel):
    """Canonical entity record eligible for portfolio holdings or diagnostics."""

    id: int
    canonical_key: str
    canonical_name: str
    ticker: str | None = None
    exchange: str | None = None
    entity_type: str
    sector: str | None = None


class HoldingInput(BaseModel):
    """User-supplied portfolio holding input."""

    entity_id: int = Field(ge=1)
    allocation_pct: float = Field(gt=0.0, le=100.0)
    notes: str | None = Field(default=None, max_length=255)


class HoldingUpdateInput(BaseModel):
    """Partial update payload for one existing holding."""

    allocation_pct: float | None = Field(default=None, gt=0.0, le=100.0)
    notes: str | None = Field(default=None, max_length=255)


class PortfolioCreateRequest(BaseModel):
    """Payload to create a new weighted portfolio."""

    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    base_currency: str = Field(default="INR", min_length=3, max_length=16)
    holdings: list[HoldingInput] = Field(min_length=1)


class PortfolioUpdateRequest(BaseModel):
    """Payload to update portfolio metadata and optionally replace holdings atomically."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    holdings: list[HoldingInput] | None = Field(default=None, min_length=1)


class ReplaceHoldingsRequest(BaseModel):
    """Payload to atomically replace all holdings of a portfolio."""

    holdings: list[HoldingInput] = Field(min_length=1)


class PortfolioHoldingResponse(BaseModel):
    """Persisted portfolio holding joined with canonical entity metadata."""

    id: int
    portfolio_id: int
    entity_id: int
    canonical_key: str
    canonical_name: str
    ticker: str | None = None
    exchange: str | None = None
    sector: str | None = None
    allocation_pct: float
    notes: str | None = None
    created_at_utc: datetime
    updated_at_utc: datetime


class PortfolioSummaryResponse(BaseModel):
    """Concise portfolio entry returned in list responses."""

    id: int
    name: str
    description: str | None = None
    base_currency: str
    is_active: bool
    holdings_count: int
    total_allocation_pct: float
    created_at_utc: datetime
    updated_at_utc: datetime


class PortfolioDetailResponse(PortfolioSummaryResponse):
    """Detailed portfolio payload including weighted holdings and sector breakdown."""

    holdings: list[PortfolioHoldingResponse] = Field(default_factory=list)
    sector_weights: dict[str, float] = Field(default_factory=dict)


class PortfolioListResponse(BaseModel):
    """List wrapper for portfolios."""

    items: list[PortfolioSummaryResponse]
    total: int
    allocation_tolerance_pct: float = ALLOCATION_TOLERANCE_PCT


class ExposureHoldingMatch(BaseModel):
    """One holding affected directly or via sector by an event."""

    entity_id: int
    canonical_key: str
    canonical_name: str
    ticker: str | None = None
    sector: str | None = None
    allocation_pct: float
    exposure_type: str  # "direct" | "sector"
    match_method: str
    matching_rationale: str = ""
    relationship_role: str
    resolution_status: str
    mention_text: str


class AmbiguousOrUnresolvedMention(BaseModel):
    """Event entity mention that could not be deterministically resolved."""

    mention_text: str
    resolution_status: str  # "ambiguous" | "unresolved"
    relationship_role: str
    match_method: str
    candidate_entity_keys: list[str] = Field(default_factory=list)
    overlapping_portfolio_tickers: list[str] = Field(default_factory=list)


class ExposureEvidenceRef(BaseModel):
    """Supporting article evidence attached to an exposed event."""

    id: int
    news_item_id: int
    evidence_title: str
    evidence_snippet: str | None = None
    matched_terms: list[str] = Field(default_factory=list)
    source_attribution: str
    canonical_url: str | None = None
    published_at_utc: datetime | None = None
    extraction_confidence: float
    factual_certainty: str


class EventExposureDetail(BaseModel):
    """One financial event evaluated against a portfolio's holdings."""

    event_id: int
    event_category: str
    headline: str
    event_date_utc: datetime | None = None
    extraction_confidence: float
    factual_certainty: str
    resolution_status: str
    needs_review: bool
    review_reason: str | None = None
    evidence_count: int
    exposure_classification: str  # direct | sector | direct_and_sector | ambiguous_or_unresolved
    direct_exposure_pct: float
    sector_exposure_pct: float
    direct_holdings: list[ExposureHoldingMatch] = Field(default_factory=list)
    sector_holdings: list[ExposureHoldingMatch] = Field(default_factory=list)
    ambiguous_or_unresolved_mentions: list[AmbiguousOrUnresolvedMention] = Field(
        default_factory=list
    )
    evidences: list[ExposureEvidenceRef] = Field(default_factory=list)


class CompanyEventReference(BaseModel):
    """Link between one company holding and one financial event."""

    event_id: int
    event_category: str
    headline: str
    event_date_utc: datetime | None = None
    exposure_type: str  # "direct" | "sector" | "ambiguous_candidate"
    match_method: str
    matching_rationale: str = ""
    relationship_role: str
    resolution_status: str
    extraction_confidence: float
    factual_certainty: str
    needs_review: bool
    evidence_count: int


class CompanyExposureDetail(BaseModel):
    """Deterministic exposure breakdown for one portfolio holding."""

    entity_id: int
    canonical_key: str
    canonical_name: str
    ticker: str | None = None
    sector: str | None = None
    allocation_pct: float
    has_direct_exposure: bool
    has_sector_exposure: bool
    direct_exposure_pct: float
    sector_exposure_pct: float
    direct_event_count: int
    sector_event_count: int
    ambiguous_candidate_count: int
    events: list[CompanyEventReference] = Field(default_factory=list)


class SectorExposureBreakdown(BaseModel):
    """Separate sector-level allocation and unique event exposure summary."""

    sector: str
    portfolio_weight_pct: float
    direct_exposed_weight_pct: float
    sector_exposed_weight_pct: float
    unique_exposed_weight_pct: float
    holding_count: int
    direct_event_count: int
    sector_event_count: int


class PortfolioExposureSummaryResponse(BaseModel):
    """Complete deterministic exposure summary for a portfolio (no predicted losses)."""

    portfolio: PortfolioDetailResponse
    generated_at_utc: datetime
    direct_exposure_pct: float
    sector_exposure_pct: float
    unique_total_exposure_pct: float
    direct_holding_count: int
    sector_holding_count: int
    direct_event_count: int
    sector_event_count: int
    ambiguous_event_count: int
    unresolved_event_count: int
    ambiguous_relevant_event_count: int
    sector_breakdown: list[SectorExposureBreakdown] = Field(default_factory=list)
    company_exposures: list[CompanyExposureDetail] = Field(default_factory=list)
    top_exposed_events: list[EventExposureDetail] = Field(default_factory=list)
    unresolved_and_ambiguous_events: list[EventExposureDetail] = Field(default_factory=list)
    boundary_note: str


class PaginatedPortfolioEventExposureResponse(BaseModel):
    """Paginated event-to-holding exposure listing."""

    portfolio_id: int
    portfolio_name: str
    items: list[EventExposureDetail]
    total: int
    page: int
    page_size: int
    total_pages: int
    available_categories: list[str] = Field(default_factory=list)


class PortfolioCompanyExposureListResponse(BaseModel):
    """Company-level exposure breakdown response."""

    portfolio_id: int
    portfolio_name: str
    direct_exposure_pct: float
    sector_exposure_pct: float
    unique_total_exposure_pct: float
    companies: list[CompanyExposureDetail]
    boundary_note: str
