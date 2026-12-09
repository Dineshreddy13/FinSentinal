from collections.abc import Callable
from datetime import UTC, datetime

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.repositories.events import EventRepository
from app.db.session import SessionLocal
from app.services.entity_resolution import DEFAULT_ENTITY_SEEDS, EntityResolver, EntitySeedSpec
from app.services.event_extraction import (
    EXTRACTION_VERSION,
    extract_events_from_news_item,
)


class EventProcessingSummary(BaseModel):
    """Summary of one event-processing batch run."""

    extraction_version: str
    started_at_utc: datetime
    finished_at_utc: datetime
    entities_seeded: int
    aliases_seeded: int
    items_examined: int
    items_processed: int
    items_no_event: int
    items_failed: int
    events_created: int
    events_merged_evidence: int
    events_needing_review: int
    errors: list[str] = Field(default_factory=list)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class EventProcessingService:
    """Coordinates reading persisted news, entity resolution, extraction, and persistence."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session] = SessionLocal,
        repository: EventRepository | None = None,
        extraction_version: str = EXTRACTION_VERSION,
        entity_seeds: tuple[EntitySeedSpec, ...] = DEFAULT_ENTITY_SEEDS,
    ) -> None:
        self._session_factory = session_factory
        self._repo = repository or EventRepository()
        self._extraction_version = extraction_version
        self._entity_seeds = entity_seeds

    def process_pending_news(
        self,
        *,
        limit: int = 100,
        reprocess_all: bool = False,
        seed_registry: bool = True,
    ) -> EventProcessingSummary:
        """Process persisted news items transactionally per item with failure recovery."""
        started = _utc_now()
        entities_seeded = 0
        aliases_seeded = 0

        with self._session_factory() as session:
            if seed_registry:
                entities_seeded, aliases_seeded = self._repo.seed_entities(
                    session, self._entity_seeds
                )
                session.commit()

            aliases = self._repo.load_entity_aliases(session)
            resolver = EntityResolver(aliases)
            pending_items = self._repo.list_pending_news_items(
                session,
                extraction_version=self._extraction_version,
                limit=limit,
                reprocess_all=reprocess_all,
            )

        items_processed = 0
        items_no_event = 0
        items_failed = 0
        events_created = 0
        events_merged = 0
        events_review = 0
        errors: list[str] = []

        for item in pending_items:
            with self._session_factory() as session:
                try:
                    extracted_events = extract_events_from_news_item(item, resolver)
                    with session.begin_nested():
                        for ev in extracted_events:
                            _, created = self._repo.upsert_extracted_event(
                                session,
                                event=ev,
                                news_item=item,
                            )
                            if created:
                                events_created += 1
                            else:
                                events_merged += 1
                            if ev.needs_review:
                                events_review += 1

                        status = "processed" if extracted_events else "no_event"
                        self._repo.record_processing_state(
                            session,
                            news_item_id=item.news_item_id,
                            extraction_version=self._extraction_version,
                            status=status,
                            events_extracted_count=len(extracted_events),
                        )
                    session.commit()
                    if extracted_events:
                        items_processed += 1
                    else:
                        items_no_event += 1
                except Exception as exc:
                    err_type = type(exc).__name__
                    err_msg = str(exc)[:500]
                    errors.append(f"news_item_id={item.news_item_id}: {err_type}: {err_msg}")
                    items_failed += 1
                    self._repo.record_processing_state(
                        session,
                        news_item_id=item.news_item_id,
                        extraction_version=self._extraction_version,
                        status="failed",
                        events_extracted_count=0,
                        error_type=err_type,
                        error_message=err_msg,
                    )
                    session.commit()

        return EventProcessingSummary(
            extraction_version=self._extraction_version,
            started_at_utc=started,
            finished_at_utc=_utc_now(),
            entities_seeded=entities_seeded,
            aliases_seeded=aliases_seeded,
            items_examined=len(pending_items),
            items_processed=items_processed,
            items_no_event=items_no_event,
            items_failed=items_failed,
            events_created=events_created,
            events_merged_evidence=events_merged,
            events_needing_review=events_review,
            errors=errors,
        )
