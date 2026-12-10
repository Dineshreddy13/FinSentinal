from collections import defaultdict

from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session, selectinload

from app.db.models import (
    Entity,
    EventEntity,
    EventEvidence,
    FinancialEvent,
    NewsItem,
    Portfolio,
    PortfolioHolding,
)


class PortfolioRepository:
    """PostgreSQL repository for portfolios, holdings, canonical entities, and event graphs."""

    def list_entities(
        self,
        session: Session,
        *,
        entity_type: str | None = "company",
    ) -> list[Entity]:
        """List active canonical entities available for portfolio holdings."""
        stmt = select(Entity).where(Entity.is_active.is_(True))
        if entity_type:
            stmt = stmt.where(Entity.entity_type == entity_type)
        stmt = stmt.order_by(asc(Entity.ticker), asc(Entity.canonical_name))
        return list(session.execute(stmt).scalars())

    def get_entities_by_ids(self, session: Session, entity_ids: list[int]) -> dict[int, Entity]:
        """Batch-fetch canonical entities keyed by primary key."""
        if not entity_ids:
            return {}
        stmt = select(Entity).where(Entity.id.in_(entity_ids))
        return {ent.id: ent for ent in session.execute(stmt).scalars()}

    def list_portfolios(
        self,
        session: Session,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Portfolio], int]:
        """List portfolios with preloaded holdings ordered newest-updated first."""
        total = int(session.execute(select(func.count(Portfolio.id))).scalar_one())
        stmt = (
            select(Portfolio)
            .options(selectinload(Portfolio.holdings).selectinload(PortfolioHolding.entity))
            .order_by(desc(Portfolio.updated_at_utc), asc(Portfolio.id))
            .offset(offset)
            .limit(limit)
        )
        return list(session.execute(stmt).scalars()), total

    def get_portfolio(self, session: Session, portfolio_id: int) -> Portfolio | None:
        """Fetch one portfolio with holdings and entities preloaded."""
        stmt = (
            select(Portfolio)
            .options(selectinload(Portfolio.holdings).selectinload(PortfolioHolding.entity))
            .where(Portfolio.id == portfolio_id)
        )
        return session.execute(stmt).scalar_one_or_none()

    def get_portfolio_by_name(self, session: Session, name: str) -> Portfolio | None:
        """Fetch a portfolio by case-insensitive normalized name."""
        stmt = select(Portfolio).where(func.lower(Portfolio.name) == name.strip().lower())
        return session.execute(stmt).scalar_one_or_none()

    def create_portfolio(
        self,
        session: Session,
        *,
        name: str,
        description: str | None,
        base_currency: str,
        holdings: list[tuple[int, float, str | None]],
    ) -> Portfolio:
        """Create portfolio and its initial holdings inside caller's transaction."""
        portfolio = Portfolio(
            name=name.strip(),
            description=description.strip() if description else None,
            base_currency=base_currency.strip().upper(),
        )
        session.add(portfolio)
        session.flush()

        for entity_id, allocation_pct, notes in holdings:
            session.add(
                PortfolioHolding(
                    portfolio_id=portfolio.id,
                    entity_id=entity_id,
                    allocation_pct=allocation_pct,
                    notes=notes.strip() if notes else None,
                )
            )
        session.flush()
        session.refresh(portfolio)
        return self.get_portfolio(session, portfolio.id)  # type: ignore[return-value]

    def replace_holdings(
        self,
        session: Session,
        portfolio: Portfolio,
        holdings: list[tuple[int, float, str | None]],
    ) -> Portfolio:
        """Atomically replace all holdings for a portfolio."""
        portfolio.holdings.clear()
        session.flush()
        for entity_id, allocation_pct, notes in holdings:
            session.add(
                PortfolioHolding(
                    portfolio_id=portfolio.id,
                    entity_id=entity_id,
                    allocation_pct=allocation_pct,
                    notes=notes.strip() if notes else None,
                )
            )
        session.flush()
        session.expire(portfolio, ["holdings"])
        return self.get_portfolio(session, portfolio.id)  # type: ignore[return-value]

    def get_holding(
        self, session: Session, portfolio_id: int, holding_id: int
    ) -> PortfolioHolding | None:
        """Fetch one holding scoped to portfolio_id."""
        stmt = (
            select(PortfolioHolding)
            .options(selectinload(PortfolioHolding.entity))
            .where(
                PortfolioHolding.id == holding_id,
                PortfolioHolding.portfolio_id == portfolio_id,
            )
        )
        return session.execute(stmt).scalar_one_or_none()

    def add_holding(
        self,
        session: Session,
        portfolio_id: int,
        *,
        entity_id: int,
        allocation_pct: float,
        notes: str | None,
    ) -> PortfolioHolding:
        """Insert a single holding inside caller's transaction."""
        holding = PortfolioHolding(
            portfolio_id=portfolio_id,
            entity_id=entity_id,
            allocation_pct=allocation_pct,
            notes=notes.strip() if notes else None,
        )
        session.add(holding)
        session.flush()
        return holding

    def delete_holding(self, session: Session, holding: PortfolioHolding) -> None:
        """Delete one holding inside caller's transaction."""
        session.delete(holding)
        session.flush()

    def delete_portfolio(self, session: Session, portfolio: Portfolio) -> None:
        """Delete a portfolio and cascade holdings."""
        session.delete(portfolio)
        session.flush()

    def load_events_for_exposure(
        self, session: Session
    ) -> tuple[
        list[FinancialEvent],
        dict[int, list[tuple[EventEntity, Entity | None]]],
        dict[int, list[tuple[EventEvidence, str | None]]],
    ]:
        """Batch-load all persisted financial events, entities, and evidences newest-first."""
        order_col = func.coalesce(FinancialEvent.event_date_utc, FinancialEvent.first_seen_at_utc)
        events = list(
            session.execute(
                select(FinancialEvent).order_by(desc(order_col), desc(FinancialEvent.id))
            ).scalars()
        )
        if not events:
            return [], {}, {}

        event_ids = [ev.id for ev in events]
        ent_rows = session.execute(
            select(EventEntity, Entity)
            .outerjoin(Entity, Entity.id == EventEntity.entity_id)
            .where(EventEntity.event_id.in_(event_ids))
            .order_by(asc(EventEntity.event_id), asc(EventEntity.id))
        ).all()
        entities_by_event: dict[int, list[tuple[EventEntity, Entity | None]]] = defaultdict(list)
        for ee, ent in ent_rows:
            entities_by_event[ee.event_id].append((ee, ent))

        ev_rows = session.execute(
            select(EventEvidence, NewsItem.canonical_url)
            .outerjoin(NewsItem, NewsItem.id == EventEvidence.news_item_id)
            .where(EventEvidence.event_id.in_(event_ids))
            .order_by(desc(EventEvidence.published_at_utc), asc(EventEvidence.id))
        ).all()
        evidences_by_event: dict[int, list[tuple[EventEvidence, str | None]]] = defaultdict(list)
        for evi, url in ev_rows:
            evidences_by_event[evi.event_id].append((evi, url))

        return events, entities_by_event, evidences_by_event
