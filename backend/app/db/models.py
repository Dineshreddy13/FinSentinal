from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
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
