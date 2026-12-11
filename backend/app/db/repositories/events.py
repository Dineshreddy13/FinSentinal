from datetime import UTC, datetime

from sqlalchemy import case, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import (
    Entity,
    EntityAlias,
    EventEntity,
    EventEvidence,
    FinancialEvent,
    NewsItem,
    NewsItemEntity,
    NewsItemProcessingState,
    NewsSource,
)
from app.services.entity_resolution import (
    DEFAULT_ENTITY_SEEDS,
    EntityAliasRecord,
    EntitySeedSpec,
    normalize_entity_text,
)
from app.services.event_extraction import ExtractedEvent, NewsItemForExtraction


def _utc_now() -> datetime:
    return datetime.now(UTC)


class EventRepository:
    """PostgreSQL repository for entities, financial events, evidence, and processing state."""

    def seed_entities(
        self,
        session: Session,
        seeds: tuple[EntitySeedSpec, ...] = DEFAULT_ENTITY_SEEDS,
    ) -> tuple[int, int]:
        """Idempotently upsert canonical entities and their aliases."""
        now = _utc_now()
        entities_count = 0
        aliases_count = 0

        for spec in seeds:
            ent_stmt = (
                pg_insert(Entity)
                .values(
                    canonical_key=spec.canonical_key,
                    canonical_name=spec.canonical_name,
                    ticker=spec.ticker,
                    exchange=spec.exchange,
                    entity_type=spec.entity_type,
                    sector=spec.sector,
                    is_active=spec.is_active,
                    created_at_utc=now,
                    updated_at_utc=now,
                )
                .on_conflict_do_update(
                    index_elements=[Entity.canonical_key],
                    set_={
                        "canonical_name": spec.canonical_name,
                        "ticker": spec.ticker,
                        "exchange": spec.exchange,
                        "entity_type": spec.entity_type,
                        "sector": spec.sector,
                        "is_active": spec.is_active,
                        "updated_at_utc": now,
                    },
                )
                .returning(Entity.id)
            )
            entity_id = session.execute(ent_stmt).scalar_one()
            entities_count += 1

            for alias_text, alias_type, is_ambiguous in spec.aliases:
                norm = normalize_entity_text(alias_text)
                if not norm:
                    continue
                alias_stmt = (
                    pg_insert(EntityAlias)
                    .values(
                        entity_id=entity_id,
                        alias_text=alias_text,
                        normalized_alias=norm,
                        alias_type=alias_type,
                        is_ambiguous=is_ambiguous,
                        created_at_utc=now,
                    )
                    .on_conflict_do_update(
                        index_elements=[EntityAlias.entity_id, EntityAlias.normalized_alias],
                        set_={
                            "alias_text": alias_text,
                            "alias_type": alias_type,
                            "is_ambiguous": is_ambiguous,
                        },
                    )
                )
                session.execute(alias_stmt)
                aliases_count += 1

        return entities_count, aliases_count

    def load_entity_aliases(self, session: Session) -> list[EntityAliasRecord]:
        """Load all active canonical entity aliases."""
        stmt = (
            select(
                Entity.id,
                Entity.canonical_key,
                Entity.canonical_name,
                Entity.ticker,
                Entity.sector,
                EntityAlias.alias_text,
                EntityAlias.normalized_alias,
                EntityAlias.alias_type,
                EntityAlias.is_ambiguous,
            )
            .join(EntityAlias, EntityAlias.entity_id == Entity.id)
            .where(Entity.is_active.is_(True))
        )
        rows = session.execute(stmt).all()
        return [
            EntityAliasRecord(
                entity_id=row.id,
                canonical_key=row.canonical_key,
                canonical_name=row.canonical_name,
                ticker=row.ticker,
                sector=row.sector,
                alias_text=row.alias_text,
                normalized_alias=row.normalized_alias,
                alias_type=row.alias_type,
                is_ambiguous=row.is_ambiguous,
            )
            for row in rows
        ]

    def list_pending_news_items(
        self,
        session: Session,
        *,
        extraction_version: str,
        limit: int = 100,
        reprocess_all: bool = False,
    ) -> list[NewsItemForExtraction]:
        """Fetch persisted news items needing extraction or reprocessing."""
        stmt = (
            select(
                NewsItem.id,
                NewsItem.title,
                NewsItem.summary,
                NewsItem.source_attribution,
                NewsSource.source_type,
                NewsItem.published_at_utc,
                NewsItem.first_seen_at_utc,
            )
            .join(NewsSource, NewsSource.id == NewsItem.source_id)
            .outerjoin(
                NewsItemProcessingState,
                NewsItemProcessingState.news_item_id == NewsItem.id,
            )
        )
        if not reprocess_all:
            stmt = stmt.where(
                or_(
                    NewsItemProcessingState.id.is_(None),
                    NewsItemProcessingState.status == "failed",
                    NewsItemProcessingState.extraction_version != extraction_version,
                )
            )
        stmt = stmt.order_by(NewsItem.id.asc()).limit(limit)
        rows = session.execute(stmt).all()
        if not rows:
            return []

        item_ids = [r.id for r in rows]
        ent_rows = session.execute(
            select(
                NewsItemEntity.news_item_id,
                NewsItemEntity.entity_type,
                NewsItemEntity.entity_value,
            ).where(NewsItemEntity.news_item_id.in_(item_ids))
        ).all()

        orgs_by_item: dict[int, list[str]] = {}
        themes_by_item: dict[int, list[str]] = {}
        for er in ent_rows:
            if er.entity_type == "organization":
                orgs_by_item.setdefault(er.news_item_id, []).append(er.entity_value)
            elif er.entity_type == "theme":
                themes_by_item.setdefault(er.news_item_id, []).append(er.entity_value)

        return [
            NewsItemForExtraction(
                news_item_id=r.id,
                title=r.title,
                summary=r.summary,
                source_attribution=r.source_attribution,
                source_type=r.source_type,
                published_at_utc=r.published_at_utc,
                first_seen_at_utc=r.first_seen_at_utc,
                organizations=orgs_by_item.get(r.id, []),
                themes=themes_by_item.get(r.id, []),
            )
            for r in rows
        ]

    def upsert_extracted_event(
        self,
        session: Session,
        *,
        event: ExtractedEvent,
        news_item: NewsItemForExtraction,
    ) -> tuple[int, bool]:
        """Idempotently persist a deduplicated financial event, entities, and evidence."""
        now = _utc_now()
        existing_id = session.execute(
            select(FinancialEvent.id).where(
                FinancialEvent.event_fingerprint == event.event_fingerprint
            )
        ).scalar_one_or_none()
        created = existing_id is None

        stmt = pg_insert(FinancialEvent).values(
            event_fingerprint=event.event_fingerprint,
            taxonomy_version=event.taxonomy_version,
            extraction_version=event.extraction_version,
            event_category=event.event_category.value,
            headline=event.headline,
            event_date_utc=event.event_date_utc,
            first_seen_at_utc=now,
            last_updated_at_utc=now,
            extraction_confidence=event.extraction_confidence,
            factual_certainty=event.factual_certainty,
            resolution_status=event.resolution_status.value,
            needs_review=event.needs_review,
            review_reason=event.review_reason,
            evidence_count=1,
        )
        upsert_stmt = stmt.on_conflict_do_update(
            index_elements=[FinancialEvent.event_fingerprint],
            set_={
                "taxonomy_version": stmt.excluded.taxonomy_version,
                "extraction_version": stmt.excluded.extraction_version,
                "event_date_utc": func.coalesce(
                    FinancialEvent.event_date_utc, stmt.excluded.event_date_utc
                ),
                "first_seen_at_utc": FinancialEvent.first_seen_at_utc,
                "last_updated_at_utc": now,
                "extraction_confidence": func.greatest(
                    FinancialEvent.extraction_confidence,
                    stmt.excluded.extraction_confidence,
                ),
                "factual_certainty": case(
                    (
                        FinancialEvent.factual_certainty == "official_regulatory_disclosure",
                        FinancialEvent.factual_certainty,
                    ),
                    else_=stmt.excluded.factual_certainty,
                ),
                "needs_review": FinancialEvent.needs_review | stmt.excluded.needs_review,
                "review_reason": func.coalesce(
                    FinancialEvent.review_reason, stmt.excluded.review_reason
                ),
            },
        ).returning(FinancialEvent.id)
        event_id = session.execute(upsert_stmt).scalar_one()

        if event.entities:
            ent_rows = [
                {
                    "event_id": event_id,
                    "entity_id": ent.entity_id,
                    "mention_text": ent.mention_text[:255],
                    "normalized_mention": ent.normalized_mention[:255],
                    "resolution_status": ent.resolution_status.value,
                    "relationship_role": ent.relationship_role,
                    "candidate_entity_keys": (
                        ",".join(ent.candidate_entity_keys) if ent.candidate_entity_keys else None
                    ),
                    "match_method": ent.match_method,
                    "created_at_utc": now,
                }
                for ent in event.entities
            ]
            ent_stmt = (
                pg_insert(EventEntity)
                .values(ent_rows)
                .on_conflict_do_nothing(
                    index_elements=["event_id", "normalized_mention", "relationship_role"]
                )
            )
            session.execute(ent_stmt)

        ev_stmt = pg_insert(EventEvidence).values(
            event_id=event_id,
            news_item_id=news_item.news_item_id,
            evidence_title=event.evidence_title,
            evidence_snippet=event.evidence_snippet,
            matched_terms=",".join(event.matched_terms) if event.matched_terms else None,
            source_attribution=news_item.source_attribution,
            published_at_utc=news_item.published_at_utc,
            extraction_confidence=event.extraction_confidence,
            factual_certainty=event.factual_certainty,
            extracted_at_utc=now,
        )
        session.execute(
            ev_stmt.on_conflict_do_update(
                index_elements=["event_id", "news_item_id"],
                set_={
                    "evidence_title": ev_stmt.excluded.evidence_title,
                    "evidence_snippet": func.coalesce(
                        ev_stmt.excluded.evidence_snippet, EventEvidence.evidence_snippet
                    ),
                    "matched_terms": ev_stmt.excluded.matched_terms,
                    "extraction_confidence": ev_stmt.excluded.extraction_confidence,
                    "extracted_at_utc": now,
                },
            )
        )

        exact_count = session.execute(
            select(func.count(EventEvidence.id)).where(EventEvidence.event_id == event_id)
        ).scalar_one()
        session.execute(
            FinancialEvent.__table__.update()
            .where(FinancialEvent.id == event_id)
            .values(evidence_count=exact_count)
        )

        return event_id, created

    def record_processing_state(
        self,
        session: Session,
        *,
        news_item_id: int,
        extraction_version: str,
        status: str,
        events_extracted_count: int = 0,
        error_type: str | None = None,
        error_message: str | None = None,
    ) -> None:
        """Record per-item processing outcome, version, and any failure details."""
        now = _utc_now()
        stmt = pg_insert(NewsItemProcessingState).values(
            news_item_id=news_item_id,
            extraction_version=extraction_version,
            status=status,
            events_extracted_count=events_extracted_count,
            error_type=error_type,
            error_message=error_message,
            processed_at_utc=now,
        )
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=[NewsItemProcessingState.news_item_id],
                set_={
                    "extraction_version": extraction_version,
                    "status": status,
                    "events_extracted_count": events_extracted_count,
                    "error_type": error_type,
                    "error_message": error_message,
                    "processed_at_utc": now,
                },
            )
        )
