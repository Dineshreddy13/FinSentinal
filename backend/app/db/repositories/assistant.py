from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.db.models import (
    Entity,
    EventEntity,
    EventEvidence,
    FinancialEvent,
    NewsItem,
    NewsItemSentiment,
    Portfolio,
    SentimentProcessingState,
)


class AssistantReadRepository:
    """Read-only database queries used by specialist financial intelligence agents."""

    def portfolio_exists(self, session: Session, portfolio_id: int) -> Portfolio | None:
        """Return persisted Portfolio header if portfolio_id exists, else None."""
        return session.get(Portfolio, portfolio_id)

    def find_persisted_events(
        self,
        session: Session,
        *,
        company_or_entity: str | None = None,
        event_category: str | None = None,
        query_terms: list[str] | None = None,
        limit: int = 10,
    ) -> list[FinancialEvent]:
        """Fetch already-persisted financial events with entities and supporting evidence."""
        stmt = select(FinancialEvent).options(
            selectinload(FinancialEvent.event_entities).selectinload(EventEntity.entity),
            selectinload(FinancialEvent.evidences).selectinload(EventEvidence.news_item),
        )
        if event_category:
            stmt = stmt.where(FinancialEvent.event_category == event_category.strip())

        if company_or_entity:
            term = company_or_entity.strip()
            pattern = f"%{term}%"
            stmt = stmt.where(
                or_(
                    FinancialEvent.headline.ilike(pattern),
                    FinancialEvent.event_entities.any(
                        or_(
                            EventEntity.mention_text.ilike(pattern),
                            EventEntity.normalized_mention.ilike(pattern),
                            EventEntity.entity.has(
                                or_(
                                    func.upper(Entity.ticker) == term.upper(),
                                    Entity.canonical_key.ilike(term),
                                    Entity.canonical_name.ilike(pattern),
                                )
                            ),
                        )
                    ),
                )
            )
        elif query_terms:
            term_clauses = []
            for tok in query_terms[:6]:
                pat = f"%{tok}%"
                term_clauses.append(FinancialEvent.headline.ilike(pat))
                term_clauses.append(
                    FinancialEvent.event_entities.any(
                        or_(
                            EventEntity.mention_text.ilike(pat),
                            EventEntity.entity.has(
                                or_(
                                    func.upper(Entity.ticker) == tok.upper(),
                                    Entity.canonical_name.ilike(pat),
                                )
                            ),
                        )
                    )
                )
            if term_clauses:
                stmt = stmt.where(or_(*term_clauses))

        order_col = func.coalesce(FinancialEvent.event_date_utc, FinancialEvent.first_seen_at_utc)
        stmt = stmt.order_by(desc(order_col), desc(FinancialEvent.id)).limit(limit)
        return list(session.scalars(stmt).all())

    def find_sentiment_predictions_for_entity(
        self,
        session: Session,
        *,
        company_or_entity: str,
        inference_version: str,
        limit: int = 20,
    ) -> list[tuple[NewsItemSentiment, NewsItem]]:
        """Return persisted FinBERT records matching a company/regulator without running FinBERT."""
        term = company_or_entity.strip()
        pattern = f"%{term}%"
        matched_news_via_events = (
            select(EventEvidence.news_item_id)
            .join(EventEntity, EventEntity.event_id == EventEvidence.event_id)
            .outerjoin(Entity, Entity.id == EventEntity.entity_id)
            .where(
                or_(
                    EventEntity.mention_text.ilike(pattern),
                    func.upper(Entity.ticker) == term.upper(),
                    Entity.canonical_key.ilike(term),
                    Entity.canonical_name.ilike(pattern),
                )
            )
        )
        stmt = (
            select(NewsItemSentiment, NewsItem)
            .join(NewsItem, NewsItem.id == NewsItemSentiment.news_item_id)
            .options(selectinload(NewsItem.source))
            .where(
                NewsItemSentiment.inference_version == inference_version,
                or_(
                    NewsItem.title.ilike(pattern),
                    NewsItem.summary.ilike(pattern),
                    NewsItem.id.in_(matched_news_via_events),
                ),
            )
            .order_by(
                desc(NewsItemSentiment.processed_at_utc),
                asc(NewsItemSentiment.news_item_id),
                asc(NewsItemSentiment.segment_type),
                asc(NewsItemSentiment.segment_index),
            )
            .limit(limit)
        )
        rows = session.execute(stmt).all()
        return [(row[0], row[1]) for row in rows]

    def get_latest_sentiment_version(self, session: Session, preferred: str) -> str:
        """Resolve active persisted FinBERT inference version cleanly."""
        versions = list(
            session.scalars(
                select(NewsItemSentiment.inference_version)
                .distinct()
                .order_by(desc(NewsItemSentiment.inference_version))
            ).all()
        )
        if preferred in versions:
            return preferred
        if versions:
            return str(versions[0])
        state_ver = session.scalar(select(SentimentProcessingState.inference_version).limit(1))
        return str(state_ver) if state_ver else preferred
