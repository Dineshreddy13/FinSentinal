from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import NewsItem, NewsItemSentiment, SentimentProcessingState
from app.services.sentiment import SentimentItemInput, SentimentSegmentResult


def _utc_now() -> datetime:
    return datetime.now(UTC)


class SentimentRepository:
    """PostgreSQL repository for append-only FinBERT sentiment predictions and state."""

    def list_pending_news_items(
        self,
        session: Session,
        *,
        model_id: str,
        model_revision: str,
        inference_version: str,
        limit: int = 100,
        reprocess_all: bool = False,
    ) -> list[SentimentItemInput]:
        """Return persisted news items needing sentiment scoring for this model revision."""
        stmt = select(
            NewsItem.id,
            NewsItem.title,
            NewsItem.summary,
            NewsItem.language,
        ).outerjoin(
            SentimentProcessingState,
            SentimentProcessingState.news_item_id == NewsItem.id,
        )

        if not reprocess_all:
            stmt = stmt.where(
                or_(
                    SentimentProcessingState.id.is_(None),
                    SentimentProcessingState.status == "failed",
                    SentimentProcessingState.model_id != model_id,
                    SentimentProcessingState.model_revision != model_revision,
                    SentimentProcessingState.inference_version != inference_version,
                )
            )

        rows = session.execute(stmt.order_by(NewsItem.id.asc()).limit(limit)).all()
        return [
            SentimentItemInput(
                news_item_id=r.id,
                title=r.title,
                summary=r.summary,
                language=r.language,
            )
            for r in rows
        ]

    def insert_sentiment_segments(
        self,
        session: Session,
        segments: Sequence[SentimentSegmentResult],
        *,
        processed_at_utc: datetime | None = None,
    ) -> tuple[int, int]:
        """Insert sentiment predictions idempotently without overwriting historical rows."""
        if not segments:
            return 0, 0

        now = processed_at_utc or _utc_now()
        rows = [
            {
                "news_item_id": seg.news_item_id,
                "segment_type": seg.segment_type,
                "segment_index": seg.segment_index,
                "input_hash": seg.input_hash,
                "status": seg.status.value,
                "positive_prob": seg.probabilities.positive if seg.probabilities else None,
                "negative_prob": seg.probabilities.negative if seg.probabilities else None,
                "neutral_prob": seg.probabilities.neutral if seg.probabilities else None,
                "predicted_label": seg.predicted_label.value if seg.predicted_label else None,
                "model_confidence": seg.model_confidence,
                "model_id": seg.model_id,
                "model_revision": seg.model_revision,
                "inference_version": seg.inference_version,
                "device": seg.device,
                "skip_reason": seg.skip_reason,
                "processed_at_utc": now,
            }
            for seg in segments
        ]

        stmt = (
            pg_insert(NewsItemSentiment)
            .values(rows)
            .on_conflict_do_nothing(
                constraint="uq_news_item_sentiments_versioned_segment",
            )
            .returning(NewsItemSentiment.id)
        )
        inserted_ids = list(session.execute(stmt).scalars())
        inserted = len(inserted_ids)
        return inserted, len(rows) - inserted

    def record_processing_state(
        self,
        session: Session,
        *,
        news_item_id: int,
        model_id: str,
        model_revision: str,
        inference_version: str,
        status: str,
        segments_scored: int = 0,
        segments_skipped: int = 0,
        error_type: str | None = None,
        error_message: str | None = None,
    ) -> None:
        """Record latest sentiment processing state for incremental cursor tracking."""
        now = _utc_now()
        stmt = pg_insert(SentimentProcessingState).values(
            news_item_id=news_item_id,
            model_id=model_id,
            model_revision=model_revision,
            inference_version=inference_version,
            status=status,
            segments_scored=segments_scored,
            segments_skipped=segments_skipped,
            error_type=error_type,
            error_message=error_message,
            processed_at_utc=now,
        )
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=[SentimentProcessingState.news_item_id],
                set_={
                    "model_id": model_id,
                    "model_revision": model_revision,
                    "inference_version": inference_version,
                    "status": status,
                    "segments_scored": segments_scored,
                    "segments_skipped": segments_skipped,
                    "error_type": error_type,
                    "error_message": error_message,
                    "processed_at_utc": now,
                },
            )
        )
