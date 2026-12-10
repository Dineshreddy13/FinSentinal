from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.services.rag_processing import AuthorizedResearchDocumentInput
from app.services.rag_retrieval import RAG_BOUNDARY_NOTE


class RagEntitySchema(BaseModel):
    """Normalized company or regulator entity attached to a RAG document."""

    entity_id: int | None = None
    canonical_key: str
    display_name: str
    ticker: str | None = None
    resolution_status: str


class RagCorpusStatusResponse(BaseModel):
    """Aggregate RAG knowledge-index status and embedding model metadata."""

    total_documents: int
    indexed_documents: int
    skipped_documents: int
    failed_documents: int
    total_chunks: int
    documents_by_source_kind: dict[str, int]
    latest_indexed_at_utc: datetime | None = None
    pipeline_version: str
    embedding_model_id: str
    embedding_model_revision: str
    embedding_model_license: str
    embedding_dimension: int
    pipeline_versions_present: list[str]
    embedding_revisions_present: list[str]
    model_loaded: bool


class RagIngestRequest(BaseModel):
    """Parameters for explicit RAG indexing over persisted news, events, and authorized docs."""

    include_news: bool = True
    include_events: bool = True
    authorized_documents: list[AuthorizedResearchDocumentInput] = Field(
        default_factory=list, max_length=25
    )
    limit: int | None = Field(default=None, ge=1, le=500)
    reprocess: bool = False


class RagIngestResponse(BaseModel):
    """Counts and provenance summary returned after RAG ingestion completes."""

    total_candidates: int
    indexed_documents: int
    reprocessed_documents: int
    unchanged_skipped: int
    duplicate_skipped: int
    non_informative_skipped: int
    failed_documents: int
    chunks_written: int
    duration_seconds: float
    pipeline_version: str
    embedding_model_id: str
    embedding_model_revision: str


class RagRetrieveRequest(BaseModel):
    """Natural-language query and structured filters for hybrid pgvector + FTS search."""

    query: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=8, ge=1, le=30)
    candidate_limit: int = Field(default=30, ge=5, le=100)
    company: str | None = Field(default=None, max_length=120)
    event_category: str | None = Field(default=None, max_length=64)
    source_key: str | None = Field(default=None, max_length=64)
    source_kind: str | None = Field(default=None, max_length=40)
    date_from: datetime | None = None
    date_to: datetime | None = None
    semantic_weight: float = Field(default=1.0, ge=0.0, le=5.0)
    lexical_weight: float = Field(default=1.0, ge=0.0, le=5.0)
    rrf_k: int = Field(default=60, ge=1, le=200)

    @model_validator(mode="after")
    def _validate_filters(self) -> "RagRetrieveRequest":
        if not self.query.strip():
            raise ValueError("query cannot be whitespace-only.")
        if (
            self.date_from is not None
            and self.date_to is not None
            and self.date_from > self.date_to
        ):
            raise ValueError("date_from cannot be later than date_to.")
        if self.semantic_weight + self.lexical_weight <= 0.0:
            raise ValueError("At least one of semantic_weight or lexical_weight must be positive.")
        return self


class RagRetrievedPassageResponse(BaseModel):
    """Single source-grounded retrieved passage with semantic, lexical, and RRF scores."""

    chunk_id: int
    document_id: int
    document_key: str
    source_kind: str
    source_key: str
    source_name: str
    title: str
    canonical_url: str | None = None
    published_at_utc: datetime | None = None
    event_category: str | None = None
    chunk_index: int
    char_start: int
    char_end: int
    passage_text: str
    chunk_hash: str
    entities: list[RagEntitySchema]
    semantic_score: float | None = None
    lexical_score: float | None = None
    combined_score: float
    semantic_rank: int | None = None
    lexical_rank: int | None = None
    retrieval_channels: list[str]
    embedding_model_id: str
    embedding_model_revision: str
    pipeline_version: str


class RagRetrieveResponse(BaseModel):
    """Hybrid search results with ranking strategy metadata and evidence boundary note."""

    query: str
    ranking_strategy: str
    rrf_k: int
    semantic_weight: float
    lexical_weight: float
    semantic_candidate_count: int
    lexical_candidate_count: int
    result_count: int
    results: list[RagRetrievedPassageResponse]
    boundary_note: str = RAG_BOUNDARY_NOTE


class RagChunkDetailResponse(BaseModel):
    """Persisted chunk text and provenance inside an indexed RAG document."""

    chunk_id: int
    chunk_index: int
    chunk_text: str
    chunk_hash: str
    token_count_approx: int
    char_start: int
    char_end: int
    embedding_model_id: str
    embedding_model_revision: str
    pipeline_version: str
    created_at_utc: datetime


class RagDocumentDetailResponse(BaseModel):
    """Full evidence detail view for one indexed or tracked RAG document."""

    document_id: int
    document_key: str
    source_kind: str
    news_item_id: int | None = None
    financial_event_id: int | None = None
    source_key: str
    source_name: str
    title: str
    canonical_url: str | None = None
    published_at_utc: datetime | None = None
    event_category: str | None = None
    normalized_text: str
    content_hash: str
    pipeline_version: str
    embedding_model_id: str
    embedding_model_revision: str
    status: str
    skip_reason: str | None = None
    error_message: str | None = None
    indexed_at_utc: datetime | None = None
    created_at_utc: datetime
    updated_at_utc: datetime
    entities: list[RagEntitySchema]
    chunks: list[RagChunkDetailResponse]
