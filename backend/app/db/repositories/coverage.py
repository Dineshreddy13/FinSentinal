from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session

from app.db.models import (
    Entity,
    EntityAlias,
    EventEntity,
    EventEvidence,
    FinancialEvent,
    IngestionRun,
    NewsItem,
    NewsItemSentiment,
    NewsSource,
    RagDocument,
    RagDocumentEntity,
)


@dataclass(frozen=True, slots=True)
class CompanyRawCounts:
    entity: Entity
    alias_count: int
    news_count: int
    event_count: int
    scored_sentiment_count: int
    rag_doc_count: int
    latest_publication_utc: datetime | None


@dataclass(frozen=True, slots=True)
class UnresolvedMentionRow:
    mention_text: str
    normalized_mention: str
    resolution_status: str
    candidate_entity_keys: str | None
    event_count: int
    sample_event_ids: list[int]


@dataclass(frozen=True, slots=True)
class NewsSourceCoverageRow:
    source_key: str
    source_name: str
    source_type: str
    feed_url: str
    item_count: int
    earliest_published_utc: datetime | None
    latest_published_utc: datetime | None
    last_run_status: str | None
    last_run_started_utc: datetime | None


class CoverageRepository:
    """Read-only database aggregations for knowledge coverage and entity audits."""

    def load_company_counts(
        self,
        session: Session,
        *,
        inference_version: str | None = None,
    ) -> tuple[list[CompanyRawCounts], int, int]:
        """Return per-company counts alongside total regulator and company entity counts."""
        entities = list(
            session.scalars(
                select(Entity).order_by(desc(Entity.is_active), asc(Entity.canonical_key))
            ).all()
        )
        companies = [e for e in entities if e.entity_type == "company"]
        regulators = [e for e in entities if e.entity_type == "regulator"]

        alias_counts = {
            int(eid): int(cnt)
            for eid, cnt in session.execute(
                select(EntityAlias.entity_id, func.count(EntityAlias.id)).group_by(
                    EntityAlias.entity_id
                )
            ).all()
        }

        # Events per entity_id (distinct financial events linked via EventEntity)
        event_stats = {
            int(eid): (int(cnt), max_dt)
            for eid, cnt, max_dt in session.execute(
                select(
                    EventEntity.entity_id,
                    func.count(func.distinct(EventEntity.event_id)),
                    func.max(
                        func.coalesce(
                            FinancialEvent.event_date_utc, FinancialEvent.first_seen_at_utc
                        )
                    ),
                )
                .join(FinancialEvent, FinancialEvent.id == EventEntity.event_id)
                .where(EventEntity.entity_id.is_not(None))
                .group_by(EventEntity.entity_id)
            ).all()
        }

        # News items per entity_id (via EventEvidence -> EventEntity link)
        news_stats = {
            int(eid): (int(cnt), max_pub)
            for eid, cnt, max_pub in session.execute(
                select(
                    EventEntity.entity_id,
                    func.count(func.distinct(EventEvidence.news_item_id)),
                    func.max(NewsItem.published_at_utc),
                )
                .join(EventEvidence, EventEvidence.event_id == EventEntity.event_id)
                .join(NewsItem, NewsItem.id == EventEvidence.news_item_id)
                .where(EventEntity.entity_id.is_not(None))
                .group_by(EventEntity.entity_id)
            ).all()
        }

        # Scored FinBERT segments per entity_id (strictly status == "scored")
        sent_stmt = (
            select(
                EventEntity.entity_id,
                func.count(func.distinct(NewsItemSentiment.id)),
            )
            .join(EventEvidence, EventEvidence.event_id == EventEntity.event_id)
            .join(NewsItemSentiment, NewsItemSentiment.news_item_id == EventEvidence.news_item_id)
            .where(
                EventEntity.entity_id.is_not(None),
                NewsItemSentiment.status == "scored",
            )
        )
        if inference_version:
            sent_stmt = sent_stmt.where(NewsItemSentiment.inference_version == inference_version)
        sent_counts = {
            int(eid): int(cnt)
            for eid, cnt in session.execute(sent_stmt.group_by(EventEntity.entity_id)).all()
        }

        # Indexed RAG documents per entity_id
        rag_stats = {
            int(eid): (int(cnt), max_pub)
            for eid, cnt, max_pub in session.execute(
                select(
                    RagDocumentEntity.entity_id,
                    func.count(func.distinct(RagDocumentEntity.rag_document_id)),
                    func.max(RagDocument.published_at_utc),
                )
                .join(RagDocument, RagDocument.id == RagDocumentEntity.rag_document_id)
                .where(
                    RagDocumentEntity.entity_id.is_not(None),
                    RagDocument.status == "indexed",
                )
                .group_by(RagDocumentEntity.entity_id)
            ).all()
        }

        rows: list[CompanyRawCounts] = []
        for comp in companies:
            ev_cnt, ev_dt = event_stats.get(comp.id, (0, None))
            news_cnt, news_dt = news_stats.get(comp.id, (0, None))
            rag_cnt, rag_dt = rag_stats.get(comp.id, (0, None))
            dates = [dt for dt in (ev_dt, news_dt, rag_dt) if dt is not None]
            latest_dt = max(dates) if dates else None
            rows.append(
                CompanyRawCounts(
                    entity=comp,
                    alias_count=alias_counts.get(comp.id, 0),
                    news_count=news_cnt,
                    event_count=ev_cnt,
                    scored_sentiment_count=sent_counts.get(comp.id, 0),
                    rag_doc_count=rag_cnt,
                    latest_publication_utc=latest_dt,
                )
            )
        return rows, len([c for c in companies if c.is_active]), len(regulators)

    def load_unresolved_and_ambiguous_mentions(
        self, session: Session
    ) -> tuple[list[UnresolvedMentionRow], list[UnresolvedMentionRow]]:
        """List distinct unresolved and ambiguous EventEntity mentions in PostgreSQL."""
        rows = session.execute(
            select(
                EventEntity.mention_text,
                EventEntity.normalized_mention,
                EventEntity.resolution_status,
                EventEntity.candidate_entity_keys,
                EventEntity.event_id,
            )
            .where(EventEntity.resolution_status.in_(["unresolved", "ambiguous"]))
            .order_by(asc(EventEntity.normalized_mention), asc(EventEntity.event_id))
        ).all()

        grouped: dict[tuple[str, str], dict] = {}
        for mention_text, norm, res_status, cands, event_id in rows:
            key = (str(res_status), str(norm))
            entry = grouped.setdefault(
                key,
                {
                    "mention_text": str(mention_text),
                    "normalized_mention": str(norm),
                    "resolution_status": str(res_status),
                    "candidate_entity_keys": str(cands) if cands else None,
                    "event_ids": set(),
                },
            )
            entry["event_ids"].add(int(event_id))

        unresolved: list[UnresolvedMentionRow] = []
        ambiguous: list[UnresolvedMentionRow] = []
        for entry in grouped.values():
            ev_ids = sorted(entry["event_ids"])
            item = UnresolvedMentionRow(
                mention_text=entry["mention_text"],
                normalized_mention=entry["normalized_mention"],
                resolution_status=entry["resolution_status"],
                candidate_entity_keys=entry["candidate_entity_keys"],
                event_count=len(ev_ids),
                sample_event_ids=ev_ids[:10],
            )
            if item.resolution_status == "unresolved":
                unresolved.append(item)
            else:
                ambiguous.append(item)
        return unresolved, ambiguous

    def load_source_coverage(self, session: Session) -> list[NewsSourceCoverageRow]:
        """Return persisted article counts and latest run status per configured NewsSource."""
        sources = list(
            session.scalars(select(NewsSource).order_by(asc(NewsSource.source_key))).all()
        )
        item_stats = {
            int(src_id): (int(cnt), min_pub, max_pub)
            for src_id, cnt, min_pub, max_pub in session.execute(
                select(
                    NewsItem.source_id,
                    func.count(NewsItem.id),
                    func.min(NewsItem.published_at_utc),
                    func.max(NewsItem.published_at_utc),
                ).group_by(NewsItem.source_id)
            ).all()
        }
        latest_run_by_source: dict[int, IngestionRun] = {}
        for run in session.scalars(
            select(IngestionRun)
            .where(IngestionRun.source_id.is_not(None))
            .order_by(desc(IngestionRun.started_at_utc), desc(IngestionRun.id))
        ).all():
            assert run.source_id is not None
            latest_run_by_source.setdefault(int(run.source_id), run)

        out: list[NewsSourceCoverageRow] = []
        for src in sources:
            cnt, min_dt, max_dt = item_stats.get(src.id, (0, None, None))
            run = latest_run_by_source.get(src.id)
            out.append(
                NewsSourceCoverageRow(
                    source_key=src.source_key,
                    source_name=src.source_name,
                    source_type=src.source_type,
                    feed_url=src.feed_url,
                    item_count=cnt,
                    earliest_published_utc=min_dt,
                    latest_published_utc=max_dt,
                    last_run_status=run.status if run else None,
                    last_run_started_utc=run.started_at_utc if run else None,
                )
            )
        return out
