from datetime import UTC, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


class NewsSource(Base):
    """Registered external news or regulatory disclosure feed source."""

    __tablename__ = "news_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    feed_url: Mapped[str] = mapped_column(Text, nullable=False)
    directory_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )

    items: Mapped[list["NewsItem"]] = relationship(back_populates="source")
    checkpoint: Mapped["IngestionCheckpoint | None"] = relationship(
        back_populates="source", uselist=False
    )


class NewsItem(Base):
    """Persisted normalized news article or regulatory disclosure item."""

    __tablename__ = "news_items"
    __table_args__ = (
        UniqueConstraint("stable_id", name="uq_news_items_stable_id"),
        UniqueConstraint("source_id", "external_id", name="uq_news_items_source_external_id"),
        Index("ix_news_items_source_published", "source_id", "published_at_utc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("news_sources.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    stable_id: Mapped[str] = mapped_column(String(64), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, index=True, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_attribution: Mapped[str] = mapped_column(String(255), nullable=False)
    domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    language: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_country: Mapped[str | None] = mapped_column(String(128), nullable=True)
    published_at_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True, nullable=True
    )
    source_timestamp_raw: Mapped[str | None] = mapped_column(String(128), nullable=True)
    first_seen_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, index=True, nullable=False
    )
    last_fetched_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    tone: Mapped[float | None] = mapped_column(Float, nullable=True)
    tone_positive: Mapped[float | None] = mapped_column(Float, nullable=True)
    tone_negative: Mapped[float | None] = mapped_column(Float, nullable=True)
    tone_polarity: Mapped[float | None] = mapped_column(Float, nullable=True)
    ingestion_delay_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)

    source: Mapped["NewsSource"] = relationship(back_populates="items")
    entities: Mapped[list["NewsItemEntity"]] = relationship(
        back_populates="news_item", cascade="all, delete-orphan"
    )


class NewsItemEntity(Base):
    """Normalized GKG organization or theme entity linked to a news item."""

    __tablename__ = "news_item_entities"
    __table_args__ = (
        UniqueConstraint(
            "news_item_id",
            "entity_type",
            "entity_value",
            name="uq_news_item_entities_item_type_value",
        ),
        Index("ix_news_item_entities_type_value", "entity_type", "entity_value"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    news_item_id: Mapped[int] = mapped_column(
        ForeignKey("news_items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_value: Mapped[str] = mapped_column(String(512), nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )

    news_item: Mapped["NewsItem"] = relationship(back_populates="entities")


class IngestionRun(Base):
    """Audit record for one news ingestion execution."""

    __tablename__ = "ingestion_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("news_sources.id", ondelete="SET NULL"), index=True, nullable=True
    )
    provider_key: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    finished_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_timestamp_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ingestion_delay_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    items_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_inserted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class IngestionCheckpoint(Base):
    """Incremental progress and recovery checkpoint per news source."""

    __tablename__ = "ingestion_checkpoints"
    __table_args__ = (UniqueConstraint("source_id", name="uq_ingestion_checkpoints_source_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("news_sources.id", ondelete="CASCADE"), nullable=False
    )
    last_successful_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("ingestion_runs.id", ondelete="SET NULL"), nullable=True
    )
    last_published_at_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_canonical_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_manifest_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_manifest_md5: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_at_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )

    source: Mapped["NewsSource"] = relationship(back_populates="checkpoint")


class Entity(Base):
    """Canonical financial entity (company, regulator, or market index)."""

    __tablename__ = "entities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    canonical_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    canonical_name: Mapped[str] = mapped_column(String(255), nullable=False)
    ticker: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    exchange: Mapped[str | None] = mapped_column(String(32), nullable=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    sector: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    industry: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )

    aliases: Mapped[list["EntityAlias"]] = relationship(
        back_populates="entity", cascade="all, delete-orphan"
    )


class EntityAlias(Base):
    """Exact or normalized alias mapping for canonical entities."""

    __tablename__ = "entity_aliases"
    __table_args__ = (
        UniqueConstraint("entity_id", "normalized_alias", name="uq_entity_aliases_entity_norm"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[int] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), index=True, nullable=False
    )
    alias_text: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_alias: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    alias_type: Mapped[str] = mapped_column(String(32), nullable=False)
    is_ambiguous: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )

    entity: Mapped["Entity"] = relationship(back_populates="aliases")


class FinancialEvent(Base):
    """Deduplicated structured financial event derived from persisted news."""

    __tablename__ = "financial_events"
    __table_args__ = (
        UniqueConstraint("event_fingerprint", name="uq_financial_events_fingerprint"),
        Index("ix_financial_events_category_date", "event_category", "event_date_utc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    taxonomy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    extraction_version: Mapped[str] = mapped_column(String(32), nullable=False)
    event_category: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    headline: Mapped[str] = mapped_column(Text, nullable=False)
    event_date_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True, nullable=True
    )
    first_seen_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    last_updated_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )
    extraction_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    factual_certainty: Mapped[str] = mapped_column(String(64), nullable=False)
    resolution_status: Mapped[str] = mapped_column(String(32), nullable=False)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, index=True, nullable=False)
    review_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    event_entities: Mapped[list["EventEntity"]] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )
    evidences: Mapped[list["EventEvidence"]] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )


class EventEntity(Base):
    """Entity relationship role and resolution record linked to a financial event."""

    __tablename__ = "event_entities"
    __table_args__ = (
        UniqueConstraint(
            "event_id",
            "normalized_mention",
            "relationship_role",
            name="uq_event_entities_event_mention_role",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(
        ForeignKey("financial_events.id", ondelete="CASCADE"), index=True, nullable=False
    )
    entity_id: Mapped[int | None] = mapped_column(
        ForeignKey("entities.id", ondelete="RESTRICT"), index=True, nullable=True
    )
    mention_text: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_mention: Mapped[str] = mapped_column(String(255), nullable=False)
    resolution_status: Mapped[str] = mapped_column(String(32), nullable=False)
    relationship_role: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_entity_keys: Mapped[str | None] = mapped_column(Text, nullable=True)
    match_method: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )

    event: Mapped["FinancialEvent"] = relationship(back_populates="event_entities")
    entity: Mapped["Entity | None"] = relationship()


class EventEvidence(Base):
    """News-article evidence supporting a deduplicated financial event."""

    __tablename__ = "event_evidence"
    __table_args__ = (
        UniqueConstraint("event_id", "news_item_id", name="uq_event_evidence_event_news_item"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(
        ForeignKey("financial_events.id", ondelete="CASCADE"), index=True, nullable=False
    )
    news_item_id: Mapped[int] = mapped_column(
        ForeignKey("news_items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    evidence_title: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    matched_terms: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_attribution: Mapped[str] = mapped_column(String(255), nullable=False)
    published_at_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    extraction_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    factual_certainty: Mapped[str] = mapped_column(String(64), nullable=False)
    extracted_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )

    event: Mapped["FinancialEvent"] = relationship(back_populates="evidences")
    news_item: Mapped["NewsItem"] = relationship()


class NewsItemProcessingState(Base):
    """Tracks deterministic extraction state, version, and failures per news item."""

    __tablename__ = "news_item_processing_states"
    __table_args__ = (
        UniqueConstraint("news_item_id", name="uq_news_item_processing_states_news_item_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    news_item_id: Mapped[int] = mapped_column(
        ForeignKey("news_items.id", ondelete="CASCADE"), nullable=False
    )
    extraction_version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    events_extracted_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    processed_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )


class NewsItemSentiment(Base):
    """Append-only FinBERT sentiment prediction per news segment and model revision."""

    __tablename__ = "news_item_sentiments"
    __table_args__ = (
        UniqueConstraint(
            "news_item_id",
            "segment_type",
            "segment_index",
            "input_hash",
            "model_id",
            "model_revision",
            "inference_version",
            name="uq_news_item_sentiments_versioned_segment",
        ),
        Index(
            "ix_news_item_sentiments_model_rev",
            "model_id",
            "model_revision",
            "inference_version",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    news_item_id: Mapped[int] = mapped_column(
        ForeignKey("news_items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    segment_type: Mapped[str] = mapped_column(String(32), nullable=False)
    segment_index: Mapped[int] = mapped_column(Integer, nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(48), index=True, nullable=False)
    positive_prob: Mapped[float | None] = mapped_column(Float, nullable=True)
    negative_prob: Mapped[float | None] = mapped_column(Float, nullable=True)
    neutral_prob: Mapped[float | None] = mapped_column(Float, nullable=True)
    predicted_label: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    model_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    model_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    inference_version: Mapped[str] = mapped_column(String(32), nullable=False)
    device: Mapped[str] = mapped_column(String(32), nullable=False)
    skip_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    processed_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )


class SentimentProcessingState(Base):
    """Tracks latest FinBERT inference cursor and failures per news item."""

    __tablename__ = "sentiment_processing_states"
    __table_args__ = (
        UniqueConstraint("news_item_id", name="uq_sentiment_processing_states_news_item_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    news_item_id: Mapped[int] = mapped_column(
        ForeignKey("news_items.id", ondelete="CASCADE"), nullable=False
    )
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    model_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    inference_version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    segments_scored: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    segments_skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    processed_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )


class Portfolio(Base):
    """Academic equity portfolio referencing canonical NIFTY 50 entities (no pricing)."""

    __tablename__ = "portfolios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    base_currency: Mapped[str] = mapped_column(String(16), default="INR", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )

    holdings: Mapped[list["PortfolioHolding"]] = relationship(
        back_populates="portfolio",
        cascade="all, delete-orphan",
        order_by="PortfolioHolding.allocation_pct.desc()",
    )


class PortfolioHolding(Base):
    """Weighted canonical entity holding belonging to one portfolio."""

    __tablename__ = "portfolio_holdings"
    __table_args__ = (
        UniqueConstraint(
            "portfolio_id",
            "entity_id",
            name="uq_portfolio_holdings_portfolio_entity",
        ),
        CheckConstraint(
            "allocation_pct > 0 AND allocation_pct <= 100",
            name="ck_portfolio_holdings_positive_pct",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(
        ForeignKey("portfolios.id", ondelete="CASCADE"), index=True, nullable=False
    )
    entity_id: Mapped[int] = mapped_column(
        ForeignKey("entities.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    allocation_pct: Mapped[float] = mapped_column(Float, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )

    portfolio: Mapped["Portfolio"] = relationship(back_populates="holdings")
    entity: Mapped["Entity"] = relationship()


class RagDocument(Base):
    """Normalized source document indexed for evidence-grounded RAG retrieval."""

    __tablename__ = "rag_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    source_kind: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    news_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("news_items.id", ondelete="CASCADE"), nullable=True, index=True
    )
    financial_event_id: Mapped[int | None] = mapped_column(
        ForeignKey("financial_events.id", ondelete="CASCADE"), nullable=True, index=True
    )
    source_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_name: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    event_category: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    normalized_text: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    pipeline_version: Mapped[str] = mapped_column(String(32), nullable=False)
    embedding_model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    embedding_model_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    skip_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    indexed_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )

    entities: Mapped[list["RagDocumentEntity"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )
    chunks: Mapped[list["RagDocumentChunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="RagDocumentChunk.chunk_index",
    )


class RagDocumentEntity(Base):
    """Normalized company/regulator entity metadata linked to an indexed RAG document."""

    __tablename__ = "rag_document_entities"
    __table_args__ = (
        UniqueConstraint("rag_document_id", "canonical_key", name="uq_rag_doc_entity_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rag_document_id: Mapped[int] = mapped_column(
        ForeignKey("rag_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entity_id: Mapped[int | None] = mapped_column(
        ForeignKey("entities.id", ondelete="SET NULL"), nullable=True, index=True
    )
    canonical_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    ticker: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    resolution_status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)

    document: Mapped["RagDocument"] = relationship(back_populates="entities")
    entity: Mapped["Entity | None"] = relationship()


class RagDocumentChunk(Base):
    """Chunked passage with local embedding vector and PostgreSQL FTS vector."""

    __tablename__ = "rag_document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_rag_chunk_doc_index"),
        Index("ix_rag_document_chunks_search_tsv", "search_tsv", postgresql_using="gin"),
        Index(
            "ix_rag_document_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("rag_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    token_count_approx: Mapped[int] = mapped_column(Integer, nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(384), nullable=False)
    search_tsv: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', chunk_text)", persisted=True),
        nullable=False,
    )
    embedding_model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    embedding_model_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    pipeline_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )

    document: Mapped["RagDocument"] = relationship(back_populates="chunks")
