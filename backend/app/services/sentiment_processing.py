import resource
import time
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.repositories.sentiment import SentimentRepository
from app.db.session import SessionLocal
from app.services.sentiment import (
    FinBERTSentimentService,
    SegmentStatus,
    SentimentSegmentResult,
)


class SentimentProcessingSummary(BaseModel):
    """Execution summary for one batch FinBERT sentiment processing run."""

    model_id: str
    model_revision: str
    inference_version: str
    device: str
    started_at_utc: datetime
    finished_at_utc: datetime
    duration_seconds: float
    peak_rss_mb: float
    items_examined: int
    items_processed: int
    items_skipped: int
    items_failed: int
    segments_scored: int
    segments_skipped: int
    segments_failed: int
    skip_reasons: dict[str, int] = Field(default_factory=dict)
    segments_inserted: int
    segments_duplicate_ignored: int
    errors: list[str] = Field(default_factory=list)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _peak_rss_mb() -> float:
    # ru_maxrss is in kilobytes on Linux
    kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(kb / 1024.0, 2)


class SentimentProcessingService:
    """Coordinates incremental batch FinBERT inference and PostgreSQL persistence."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session] = SessionLocal,
        repository: SentimentRepository | None = None,
        sentiment_service: FinBERTSentimentService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._session_factory = session_factory
        self._repo = repository or SentimentRepository()
        self._sentiment = sentiment_service or FinBERTSentimentService(self._settings)

    def process_pending_news(
        self,
        *,
        limit: int = 100,
        reprocess_all: bool = False,
    ) -> SentimentProcessingSummary:
        """Load pending persisted news items, run batched inference once, and persist results."""
        started = _utc_now()
        perf_start = time.perf_counter()

        with self._session_factory() as session:
            pending_items = self._repo.list_pending_news_items(
                session,
                model_id=self._settings.finbert_model_id,
                model_revision=self._settings.finbert_model_revision,
                inference_version=self._settings.finbert_inference_version,
                limit=limit,
                reprocess_all=reprocess_all,
            )

        grouped_results: dict[int, list[SentimentSegmentResult]] = defaultdict(list)
        batch_error: str | None = None
        if pending_items:
            try:
                all_results = self._sentiment.analyze_items(pending_items)
                for res in all_results:
                    grouped_results[res.news_item_id].append(res)
            except Exception as exc:
                batch_error = f"{type(exc).__name__}: {exc}"

        items_processed = 0
        items_skipped = 0
        items_failed = 0
        segments_scored = 0
        segments_skipped = 0
        segments_failed = 0
        skip_reasons: dict[str, int] = defaultdict(int)
        segments_inserted = 0
        segments_dup_ignored = 0
        errors: list[str] = []

        for item in pending_items:
            with self._session_factory() as session:
                if batch_error is not None:
                    # Fallback per-record inference if batch execution failed so healthy
                    # items still succeed and only failing items are marked failed.
                    try:
                        item_results = self._sentiment.analyze_items([item])
                    except Exception as exc:
                        err_type = type(exc).__name__
                        err_msg = str(exc)[:500]
                        errors.append(f"news_item_id={item.news_item_id}: {err_type}: {err_msg}")
                        items_failed += 1
                        segments_failed += self._estimate_failed_segments(item)
                        self._repo.record_processing_state(
                            session,
                            news_item_id=item.news_item_id,
                            model_id=self._settings.finbert_model_id,
                            model_revision=self._settings.finbert_model_revision,
                            inference_version=self._settings.finbert_inference_version,
                            status="failed",
                            error_type=err_type,
                            error_message=err_msg,
                        )
                        session.commit()
                        continue
                else:
                    item_results = grouped_results.get(item.news_item_id, [])

                try:
                    with session.begin_nested():
                        ins, dup = self._repo.insert_sentiment_segments(session, item_results)
                        scored_cnt = sum(
                            1 for r in item_results if r.status == SegmentStatus.SCORED
                        )
                        skip_cnt = len(item_results) - scored_cnt
                        item_status = "processed" if scored_cnt > 0 else "skipped"
                        self._repo.record_processing_state(
                            session,
                            news_item_id=item.news_item_id,
                            model_id=self._settings.finbert_model_id,
                            model_revision=self._settings.finbert_model_revision,
                            inference_version=self._settings.finbert_inference_version,
                            status=item_status,
                            segments_scored=scored_cnt,
                            segments_skipped=skip_cnt,
                        )
                    session.commit()
                    segments_inserted += ins
                    segments_dup_ignored += dup
                    segments_scored += scored_cnt
                    segments_skipped += skip_cnt
                    for r in item_results:
                        if r.status != SegmentStatus.SCORED:
                            key = r.skip_reason or r.status.value
                            skip_reasons[key] += 1
                    if scored_cnt > 0:
                        items_processed += 1
                    else:
                        items_skipped += 1
                except Exception as exc:
                    err_type = type(exc).__name__
                    err_msg = str(exc)[:500]
                    errors.append(f"news_item_id={item.news_item_id}: {err_type}: {err_msg}")
                    items_failed += 1
                    segments_failed += max(1, len(item_results))
                    self._repo.record_processing_state(
                        session,
                        news_item_id=item.news_item_id,
                        model_id=self._settings.finbert_model_id,
                        model_revision=self._settings.finbert_model_revision,
                        inference_version=self._settings.finbert_inference_version,
                        status="failed",
                        error_type=err_type,
                        error_message=err_msg,
                    )
                    session.commit()

        elapsed = round(time.perf_counter() - perf_start, 3)
        return SentimentProcessingSummary(
            model_id=self._settings.finbert_model_id,
            model_revision=self._settings.finbert_model_revision,
            inference_version=self._settings.finbert_inference_version,
            device=self._settings.finbert_device,
            started_at_utc=started,
            finished_at_utc=_utc_now(),
            duration_seconds=elapsed,
            peak_rss_mb=_peak_rss_mb(),
            items_examined=len(pending_items),
            items_processed=items_processed,
            items_skipped=items_skipped,
            items_failed=items_failed,
            segments_scored=segments_scored,
            segments_skipped=segments_skipped,
            segments_failed=segments_failed,
            skip_reasons=dict(sorted(skip_reasons.items())),
            segments_inserted=segments_inserted,
            segments_duplicate_ignored=segments_dup_ignored,
            errors=errors,
        )

    def _estimate_failed_segments(self, item: object) -> int:
        try:
            segs, _ = self._sentiment.prepare_segments(
                item,  # type: ignore[arg-type]
                count_tokens=lambda txt: len(txt.split()),
            )
            return max(1, len(segs))
        except Exception:
            return 1
