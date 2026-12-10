from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import asc, case, desc, func, or_, select
from sqlalchemy.orm import Session

from app.db.models import (
    Entity,
    EventEntity,
    EventEvidence,
    FinancialEvent,
    IngestionRun,
    NewsItem,
    NewsItemEntity,
    NewsItemSentiment,
    NewsSource,
    SentimentProcessingState,
)


@dataclass(frozen=True, slots=True)
class NewsRowRecord:
    """Joined news item + source projection."""

    item: NewsItem
    source: NewsSource


@dataclass(frozen=True, slots=True)
class SentimentRowRecord:
    """Joined sentiment row with parent news item and source metadata."""

    sentiment: NewsItemSentiment
    news_title: str
    published_at_utc: object
    source_key: str
    source_name: str


class ResearchReadRepository:
    """Read-only SQLAlchemy queries powering FinSentinel research APIs."""

    def list_sources(self, session: Session) -> list[NewsSource]:
        """Return registered news sources sorted alphabetically."""
        stmt = select(NewsSource).order_by(asc(NewsSource.source_name), asc(NewsSource.source_key))
        return list(session.execute(stmt).scalars())

    def get_latest_ingestion_run(
        self, session: Session
    ) -> tuple[IngestionRun, NewsSource | None] | None:
        """Return the latest ingestion run joined with its optional source."""
        stmt = (
            select(IngestionRun, NewsSource)
            .outerjoin(NewsSource, NewsSource.id == IngestionRun.source_id)
            .order_by(desc(IngestionRun.started_at_utc), desc(IngestionRun.id))
            .limit(1)
        )
        row = session.execute(stmt).first()
        if row is None:
            return None
        return row[0], row[1]

    def count_news_and_events(self, session: Session) -> tuple[int, int, int]:
        """Return (news_count, events_count, events_needing_review_count)."""
        news_count = session.execute(select(func.count(NewsItem.id))).scalar_one()
        events_count = session.execute(select(func.count(FinancialEvent.id))).scalar_one()
        review_count = session.execute(
            select(func.count(FinancialEvent.id)).where(FinancialEvent.needs_review.is_(True))
        ).scalar_one()
        return int(news_count), int(events_count), int(review_count)

    def list_news_paginated(
        self,
        session: Session,
        *,
        page: int,
        page_size: int,
        source_key: str | None = None,
        query: str | None = None,
    ) -> tuple[list[NewsRowRecord], int]:
        """Return filtered, paginated news items ordered newest-first."""
        base = select(NewsItem, NewsSource).join(NewsSource, NewsSource.id == NewsItem.source_id)
        count_stmt = select(func.count(NewsItem.id)).join(
            NewsSource, NewsSource.id == NewsItem.source_id
        )

        filters = []
        if source_key:
            filters.append(NewsSource.source_key == source_key.strip())
        if query and query.strip():
            pattern = f"%{query.strip()}%"
            filters.append(
                or_(
                    NewsItem.title.ilike(pattern),
                    NewsItem.summary.ilike(pattern),
                )
            )
        if filters:
            base = base.where(*filters)
            count_stmt = count_stmt.where(*filters)

        total = int(session.execute(count_stmt).scalar_one())
        order_col = func.coalesce(NewsItem.published_at_utc, NewsItem.first_seen_at_utc)
        offset = (page - 1) * page_size
        rows = session.execute(
            base.order_by(desc(order_col), desc(NewsItem.id)).offset(offset).limit(page_size)
        ).all()
        return [NewsRowRecord(item=r[0], source=r[1]) for r in rows], total

    def get_news_detail(self, session: Session, news_id: int) -> NewsRowRecord | None:
        """Fetch one news item joined with its NewsSource."""
        stmt = (
            select(NewsItem, NewsSource)
            .join(NewsSource, NewsSource.id == NewsItem.source_id)
            .where(NewsItem.id == news_id)
        )
        row = session.execute(stmt).first()
        if row is None:
            return None
        return NewsRowRecord(item=row[0], source=row[1])

    def load_entities_for_news_ids(
        self, session: Session, news_ids: list[int]
    ) -> dict[int, list[NewsItemEntity]]:
        """Batch-load extracted NewsItemEntity records grouped by news_item_id."""
        if not news_ids:
            return {}
        stmt = (
            select(NewsItemEntity)
            .where(NewsItemEntity.news_item_id.in_(news_ids))
            .order_by(
                asc(NewsItemEntity.news_item_id),
                asc(NewsItemEntity.entity_type),
                asc(NewsItemEntity.entity_value),
            )
        )
        grouped: dict[int, list[NewsItemEntity]] = defaultdict(list)
        for ent in session.execute(stmt).scalars():
            grouped[ent.news_item_id].append(ent)
        return grouped

    def load_sentiment_states_for_news_ids(
        self, session: Session, news_ids: list[int]
    ) -> dict[int, SentimentProcessingState]:
        """Batch-load SentimentProcessingState keyed by news_item_id."""
        if not news_ids:
            return {}
        stmt = select(SentimentProcessingState).where(
            SentimentProcessingState.news_item_id.in_(news_ids)
        )
        return {row.news_item_id: row for row in session.execute(stmt).scalars()}

    def load_related_events_for_news(self, session: Session, news_id: int) -> list[FinancialEvent]:
        """Return distinct FinancialEvent rows citing news_id as evidence."""
        stmt = (
            select(FinancialEvent)
            .join(EventEvidence, EventEvidence.event_id == FinancialEvent.id)
            .where(EventEvidence.news_item_id == news_id)
            .distinct()
            .order_by(desc(FinancialEvent.event_date_utc), desc(FinancialEvent.id))
        )
        return list(session.execute(stmt).scalars())

    def load_sentiments_for_news(self, session: Session, news_id: int) -> list[NewsItemSentiment]:
        """Return all persisted segment sentiment records for one news article."""
        stmt = (
            select(NewsItemSentiment)
            .where(NewsItemSentiment.news_item_id == news_id)
            .order_by(
                desc(NewsItemSentiment.inference_version),
                asc(NewsItemSentiment.segment_type),
                asc(NewsItemSentiment.segment_index),
            )
        )
        return list(session.execute(stmt).scalars())

    def list_event_filter_options(self, session: Session) -> tuple[list[str], list[str]]:
        """Return distinct persisted event categories and resolution statuses."""
        cats = list(
            session.execute(
                select(FinancialEvent.event_category)
                .distinct()
                .order_by(asc(FinancialEvent.event_category))
            ).scalars()
        )
        statuses = list(
            session.execute(
                select(FinancialEvent.resolution_status)
                .distinct()
                .order_by(asc(FinancialEvent.resolution_status))
            ).scalars()
        )
        return cats, statuses

    def list_events_paginated(
        self,
        session: Session,
        *,
        page: int,
        page_size: int,
        category: str | None = None,
        needs_review: bool | None = None,
        resolution_status: str | None = None,
    ) -> tuple[list[FinancialEvent], int]:
        """Return paginated deduplicated financial events."""
        stmt = select(FinancialEvent)
        count_stmt = select(func.count(FinancialEvent.id))

        filters = []
        if category:
            filters.append(FinancialEvent.event_category == category.strip())
        if needs_review is not None:
            filters.append(FinancialEvent.needs_review.is_(needs_review))
        if resolution_status:
            filters.append(FinancialEvent.resolution_status == resolution_status.strip())
        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)

        total = int(session.execute(count_stmt).scalar_one())
        order_col = func.coalesce(FinancialEvent.event_date_utc, FinancialEvent.first_seen_at_utc)
        offset = (page - 1) * page_size
        events = list(
            session.execute(
                stmt.order_by(desc(order_col), desc(FinancialEvent.id))
                .offset(offset)
                .limit(page_size)
            ).scalars()
        )
        return events, total

    def get_event_by_id(self, session: Session, event_id: int) -> FinancialEvent | None:
        """Fetch one financial event by ID."""
        return session.get(FinancialEvent, event_id)

    def load_entities_for_events(
        self, session: Session, event_ids: list[int]
    ) -> dict[int, list[tuple[EventEntity, Entity | None]]]:
        """Batch-load EventEntity + optional Entity rows keyed by event_id."""
        if not event_ids:
            return {}
        stmt = (
            select(EventEntity, Entity)
            .outerjoin(Entity, Entity.id == EventEntity.entity_id)
            .where(EventEntity.event_id.in_(event_ids))
            .order_by(asc(EventEntity.event_id), asc(EventEntity.id))
        )
        grouped: dict[int, list[tuple[EventEntity, Entity | None]]] = defaultdict(list)
        for ev_ent, ent in session.execute(stmt).all():
            grouped[ev_ent.event_id].append((ev_ent, ent))
        return grouped

    def load_evidences_for_events(
        self, session: Session, event_ids: list[int]
    ) -> dict[int, list[tuple[EventEvidence, str | None]]]:
        """Batch-load EventEvidence joined with canonical_url keyed by event_id."""
        if not event_ids:
            return {}
        stmt = (
            select(EventEvidence, NewsItem.canonical_url)
            .outerjoin(NewsItem, NewsItem.id == EventEvidence.news_item_id)
            .where(EventEvidence.event_id.in_(event_ids))
            .order_by(desc(EventEvidence.published_at_utc), asc(EventEvidence.id))
        )
        grouped: dict[int, list[tuple[EventEvidence, str | None]]] = defaultdict(list)
        for ev, url in session.execute(stmt).all():
            grouped[ev.event_id].append((ev, url))
        return grouped

    def list_sentiment_filter_options(self, session: Session) -> tuple[list[str], list[str]]:
        """Return distinct persisted inference_version and status values."""
        versions = list(
            session.execute(
                select(NewsItemSentiment.inference_version)
                .distinct()
                .order_by(desc(NewsItemSentiment.inference_version))
            ).scalars()
        )
        statuses = list(
            session.execute(
                select(NewsItemSentiment.status).distinct().order_by(asc(NewsItemSentiment.status))
            ).scalars()
        )
        return versions, statuses

    def get_sentiment_aggregates(
        self,
        session: Session,
        *,
        inference_version: str | None,
    ) -> tuple[
        list[tuple[str, int, int, int, int, int, int, float | None]],
        dict[str, int],
        dict[str, int],
        tuple[str, str, str] | None,
    ]:
        """Aggregate segment-type breakdowns, skip reasons, and processing state counts."""
        version_filter = (
            [NewsItemSentiment.inference_version == inference_version]
            if inference_version and inference_version != "all"
            else []
        )

        seg_stmt = (
            select(
                NewsItemSentiment.segment_type,
                func.count(NewsItemSentiment.id).label("total"),
                func.sum(case((NewsItemSentiment.status == "scored", 1), else_=0)).label("scored"),
                func.sum(case((NewsItemSentiment.status != "scored", 1), else_=0)).label("skipped"),
                func.sum(
                    case(
                        (
                            (NewsItemSentiment.status == "scored")
                            & (NewsItemSentiment.predicted_label == "positive"),
                            1,
                        ),
                        else_=0,
                    )
                ).label("positive"),
                func.sum(
                    case(
                        (
                            (NewsItemSentiment.status == "scored")
                            & (NewsItemSentiment.predicted_label == "negative"),
                            1,
                        ),
                        else_=0,
                    )
                ).label("negative"),
                func.sum(
                    case(
                        (
                            (NewsItemSentiment.status == "scored")
                            & (NewsItemSentiment.predicted_label == "neutral"),
                            1,
                        ),
                        else_=0,
                    )
                ).label("neutral"),
                func.avg(
                    case(
                        (
                            NewsItemSentiment.status == "scored",
                            NewsItemSentiment.model_confidence,
                        ),
                        else_=None,
                    )
                ).label("avg_conf"),
            )
            .where(*version_filter)
            .group_by(NewsItemSentiment.segment_type)
            .order_by(asc(NewsItemSentiment.segment_type))
        )

        seg_rows = [
            (
                str(r.segment_type),
                int(r.total or 0),
                int(r.scored or 0),
                int(r.skipped or 0),
                int(r.positive or 0),
                int(r.negative or 0),
                int(r.neutral or 0),
                round(float(r.avg_conf), 4) if r.avg_conf is not None else None,
            )
            for r in session.execute(seg_stmt).all()
        ]

        skip_stmt = (
            select(
                func.coalesce(NewsItemSentiment.skip_reason, NewsItemSentiment.status).label(
                    "reason"
                ),
                func.count(NewsItemSentiment.id),
            )
            .where(NewsItemSentiment.status != "scored", *version_filter)
            .group_by("reason")
            .order_by(desc(func.count(NewsItemSentiment.id)))
        )
        skip_reasons = {str(r[0]): int(r[1]) for r in session.execute(skip_stmt).all()}

        state_filter = (
            [SentimentProcessingState.inference_version == inference_version]
            if inference_version and inference_version != "all"
            else []
        )
        state_stmt = (
            select(SentimentProcessingState.status, func.count(SentimentProcessingState.id))
            .where(*state_filter)
            .group_by(SentimentProcessingState.status)
        )
        state_counts = {str(r[0]): int(r[1]) for r in session.execute(state_stmt).all()}

        meta_stmt = (
            select(
                NewsItemSentiment.model_id,
                NewsItemSentiment.model_revision,
                NewsItemSentiment.inference_version,
            )
            .where(*version_filter)
            .order_by(desc(NewsItemSentiment.processed_at_utc))
            .limit(1)
        )
        meta_row = session.execute(meta_stmt).first()
        meta = (str(meta_row[0]), str(meta_row[1]), str(meta_row[2])) if meta_row else None
        return seg_rows, skip_reasons, state_counts, meta

    def list_sentiments_paginated(
        self,
        session: Session,
        *,
        page: int,
        page_size: int,
        predicted_label: str | None = None,
        segment_type: str | None = None,
        status: str | None = None,
        inference_version: str | None = None,
    ) -> tuple[list[SentimentRowRecord], int]:
        """Return paginated sentiment predictions joined with parent news item & source."""
        base = (
            select(
                NewsItemSentiment,
                NewsItem.title,
                NewsItem.published_at_utc,
                NewsSource.source_key,
                NewsSource.source_name,
            )
            .join(NewsItem, NewsItem.id == NewsItemSentiment.news_item_id)
            .join(NewsSource, NewsSource.id == NewsItem.source_id)
        )
        count_stmt = select(func.count(NewsItemSentiment.id))

        filters = []
        if predicted_label:
            filters.append(NewsItemSentiment.predicted_label == predicted_label.strip())
        if segment_type:
            filters.append(NewsItemSentiment.segment_type == segment_type.strip())
        if status:
            filters.append(NewsItemSentiment.status == status.strip())
        if inference_version and inference_version != "all":
            filters.append(NewsItemSentiment.inference_version == inference_version.strip())

        if filters:
            base = base.where(*filters)
            count_stmt = count_stmt.where(*filters)

        total = int(session.execute(count_stmt).scalar_one())
        offset = (page - 1) * page_size
        rows = session.execute(
            base.order_by(
                desc(NewsItemSentiment.processed_at_utc),
                desc(NewsItemSentiment.news_item_id),
                asc(NewsItemSentiment.segment_type),
                asc(NewsItemSentiment.segment_index),
            )
            .offset(offset)
            .limit(page_size)
        ).all()
        return [
            SentimentRowRecord(
                sentiment=r[0],
                news_title=r[1],
                published_at_utc=r[2],
                source_key=r[3],
                source_name=r[4],
            )
            for r in rows
        ], total
