from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field


def ensure_utc(dt: datetime) -> datetime:
    """Normalize any datetime instance to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class SourceOption(BaseModel):
    """Registered news source filter option."""

    source_key: str
    source_name: str
    source_type: str


class NewsEntityTag(BaseModel):
    """Extracted entity or theme attached to a news item."""

    entity_type: str
    entity_value: str


class SentimentStateSummary(BaseModel):
    """Per-article sentiment processing cursor summary."""

    model_config = ConfigDict(protected_namespaces=())

    status: str
    inference_version: str
    model_id: str
    model_revision: str
    segments_scored: int
    segments_skipped: int
    processed_at_utc: datetime


class NewsArticleListItem(BaseModel):
    """Summary representation of a persisted news item."""

    id: int
    source_key: str
    source_name: str
    title: str
    summary: str | None = None
    url: str
    canonical_url: str
    source_attribution: str
    domain: str | None = None
    language: str | None = None
    published_at_utc: datetime | None = None
    first_seen_at_utc: datetime
    last_fetched_at_utc: datetime
    entities: list[NewsEntityTag] = Field(default_factory=list)
    sentiment_state: SentimentStateSummary | None = None


class RelatedEventBrief(BaseModel):
    """Concise event link shown on news detail views."""

    id: int
    event_category: str
    headline: str
    event_date_utc: datetime | None = None
    extraction_confidence: float
    resolution_status: str
    needs_review: bool


class SentimentPredictionItem(BaseModel):
    """Persisted sentiment segment output with explicit skip metadata."""

    model_config = ConfigDict(protected_namespaces=())

    id: int
    news_item_id: int
    news_title: str
    source_key: str
    source_name: str
    published_at_utc: datetime | None = None
    segment_type: str
    segment_index: int
    input_hash: str
    status: str
    skip_reason: str | None = None
    predicted_label: str | None = None
    model_confidence: float | None = None
    positive_prob: float | None = None
    negative_prob: float | None = None
    neutral_prob: float | None = None
    model_id: str
    model_revision: str
    inference_version: str
    device: str
    processed_at_utc: datetime


class NewsArticleDetailResponse(NewsArticleListItem):
    """Detailed news item payload including linked events and segment sentiments."""

    ingestion_delay_seconds: float | None = None
    related_events: list[RelatedEventBrief] = Field(default_factory=list)
    sentiments: list[SentimentPredictionItem] = Field(default_factory=list)


class PaginatedNewsResponse(BaseModel):
    """Paginated news listing with filter metadata."""

    items: list[NewsArticleListItem]
    total: int
    page: int
    page_size: int
    total_pages: int
    available_sources: list[SourceOption] = Field(default_factory=list)


class EventEntityDetail(BaseModel):
    """Entity mention and canonical resolution details attached to a financial event."""

    id: int
    entity_id: int | None = None
    canonical_key: str | None = None
    canonical_name: str | None = None
    ticker: str | None = None
    sector: str | None = None
    mention_text: str
    resolution_status: str
    relationship_role: str
    match_method: str
    candidate_entity_keys: list[str] = Field(default_factory=list)


class EventEvidenceItem(BaseModel):
    """Supporting article evidence linked to a financial event."""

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
    extracted_at_utc: datetime


class FinancialEventListItem(BaseModel):
    """Deduplicated financial event summary with entities and evidence links."""

    id: int
    event_category: str
    headline: str
    event_date_utc: datetime | None = None
    first_seen_at_utc: datetime
    last_updated_at_utc: datetime
    extraction_confidence: float
    factual_certainty: str
    resolution_status: str
    needs_review: bool
    review_reason: str | None = None
    evidence_count: int
    taxonomy_version: str
    extraction_version: str
    entities: list[EventEntityDetail] = Field(default_factory=list)
    evidences: list[EventEvidenceItem] = Field(default_factory=list)


class FinancialEventDetailResponse(FinancialEventListItem):
    """Detailed financial event payload including deterministic fingerprint."""

    event_fingerprint: str


class PaginatedEventsResponse(BaseModel):
    """Paginated financial events response with filter metadata."""

    items: list[FinancialEventListItem]
    total: int
    page: int
    page_size: int
    total_pages: int
    available_categories: list[str] = Field(default_factory=list)
    available_resolution_statuses: list[str] = Field(default_factory=list)


class SentimentDistribution(BaseModel):
    """Scored label counts kept strictly separate from skipped segments."""

    positive: int = 0
    negative: int = 0
    neutral: int = 0


class SegmentTypeSummary(BaseModel):
    """Sentiment breakdown for one segment type (headline vs summary_chunk)."""

    segment_type: str
    total_segments: int
    scored_segments: int
    skipped_segments: int
    positive: int
    negative: int
    neutral: int
    avg_confidence: float | None = None


class EvaluationBoundaryInfo(BaseModel):
    """Explicit separation between model predictions and human-annotated evaluation accuracy."""

    measured_accuracy: float | None = None
    annotated_samples: int = 0
    note: str


class SentimentSummaryResponse(BaseModel):
    """Aggregated FinBERT sentiment metrics for persisted predictions."""

    model_config = ConfigDict(protected_namespaces=())

    model_id: str
    model_revision: str
    inference_version: str
    available_inference_versions: list[str] = Field(default_factory=list)
    available_statuses: list[str] = Field(default_factory=list)
    total_segments: int
    scored_segments: int
    skipped_segments: int
    label_distribution: SentimentDistribution
    by_segment_type: list[SegmentTypeSummary] = Field(default_factory=list)
    skip_reasons: dict[str, int] = Field(default_factory=dict)
    processing_state_counts: dict[str, int] = Field(default_factory=dict)
    evaluation_boundary: EvaluationBoundaryInfo


class PaginatedSentimentResponse(BaseModel):
    """Paginated sentiment prediction rows with filter options."""

    items: list[SentimentPredictionItem]
    total: int
    page: int
    page_size: int
    total_pages: int
    available_inference_versions: list[str] = Field(default_factory=list)
    available_statuses: list[str] = Field(default_factory=list)


class IngestionStatusSummary(BaseModel):
    """Latest news ingestion execution telemetry from PostgreSQL."""

    id: int
    provider_key: str
    source_key: str | None = None
    source_name: str | None = None
    status: str
    started_at_utc: datetime
    finished_at_utc: datetime | None = None
    source_timestamp_utc: datetime | None = None
    ingestion_delay_seconds: float | None = None
    items_fetched: int
    items_inserted: int
    items_updated: int
    items_skipped: int
    error_type: str | None = None


class DashboardSummaryResponse(BaseModel):
    """Top-level live database metrics and recent items for the Overview page."""

    model_config = ConfigDict(protected_namespaces=())

    generated_at_utc: datetime
    news_count: int
    events_count: int
    events_needing_review_count: int
    sentiment_total_segments: int
    sentiment_scored_count: int
    sentiment_skipped_count: int
    active_inference_version: str
    active_model_id: str
    active_model_revision: str
    sentiment_distribution: SentimentDistribution
    skip_reasons: dict[str, int] = Field(default_factory=dict)
    evaluation_boundary: EvaluationBoundaryInfo
    latest_ingestion: IngestionStatusSummary | None = None
    recent_news: list[NewsArticleListItem] = Field(default_factory=list)
    recent_events: list[FinancialEventListItem] = Field(default_factory=list)
    sources: list[SourceOption] = Field(default_factory=list)
