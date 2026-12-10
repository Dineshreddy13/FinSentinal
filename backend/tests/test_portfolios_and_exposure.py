from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api import portfolios as portfolios_api
from app.api.schemas_portfolio import (
    HoldingInput,
    PortfolioCreateRequest,
    PortfolioDetailResponse,
    PortfolioHoldingResponse,
    ReplaceHoldingsRequest,
)
from app.db.session import get_db
from app.main import app
from app.services.portfolio_exposure import (
    EventGraphInput,
    PortfolioConflictError,
    PortfolioManagementService,
    PortfolioValidationError,
    analyze_portfolio_exposure,
)


def _ts() -> datetime:
    return datetime(2026, 12, 10, 6, 0, tzinfo=UTC)


class _MockSession:
    def __init__(self) -> None:
        self.committed = 0
        self.rolled_back = 0

    def commit(self) -> None:
        self.committed += 1

    def rollback(self) -> None:
        self.rolled_back += 1


class _InMemoryPortfolioRepo:
    """In-memory fake mirroring PortfolioRepository contracts for rollback & CRUD tests."""

    def __init__(self, *, fail_on_replace: bool = False) -> None:
        now = _ts()
        self.fail_on_replace = fail_on_replace
        self.entities: dict[int, object] = {
            1: SimpleNamespace(
                id=1,
                canonical_key="NSE:INFY",
                canonical_name="Infosys Limited",
                ticker="INFY",
                exchange="NSE",
                entity_type="company",
                sector="Information Technology",
                is_active=True,
            ),
            2: SimpleNamespace(
                id=2,
                canonical_key="NSE:TCS",
                canonical_name="Tata Consultancy Services Limited",
                ticker="TCS",
                exchange="NSE",
                entity_type="company",
                sector="Information Technology",
                is_active=True,
            ),
            3: SimpleNamespace(
                id=3,
                canonical_key="NSE:HDFCBANK",
                canonical_name="HDFC Bank Limited",
                ticker="HDFCBANK",
                exchange="NSE",
                entity_type="company",
                sector="Financial Services",
                is_active=True,
            ),
            4: SimpleNamespace(
                id=4,
                canonical_key="NSE:TATAMOTORS",
                canonical_name="Tata Motors Limited",
                ticker="TATAMOTORS",
                exchange="NSE",
                entity_type="company",
                sector="Automobile and Auto Components",
                is_active=True,
            ),
            5: SimpleNamespace(
                id=5,
                canonical_key="REG:RBI",
                canonical_name="Reserve Bank of India",
                ticker=None,
                exchange=None,
                entity_type="regulator",
                sector="Monetary & Banking Regulation",
                is_active=True,
            ),
        }
        self.portfolios: dict[int, SimpleNamespace] = {}
        self._next_pid = 1
        self._next_hid = 1
        self.now = now
        self.events: list[SimpleNamespace] = []
        self.event_entities: dict[int, list[tuple[SimpleNamespace, SimpleNamespace | None]]] = {}
        self.event_evidences: dict[int, list[tuple[SimpleNamespace, str | None]]] = {}

    def list_entities(self, session, *, entity_type="company"):
        return [
            e
            for e in self.entities.values()
            if entity_type is None or e.entity_type == entity_type  # type: ignore[attr-defined]
        ]

    def get_entities_by_ids(self, session, entity_ids):
        return {eid: self.entities[eid] for eid in entity_ids if eid in self.entities}

    def list_portfolios(self, session, *, limit=50, offset=0):
        all_p = list(self.portfolios.values())
        return all_p[offset : offset + limit], len(all_p)

    def get_portfolio(self, session, portfolio_id):
        return self.portfolios.get(portfolio_id)

    def get_portfolio_by_name(self, session, name):
        for p in self.portfolios.values():
            if p.name.lower() == name.strip().lower():
                return p
        return None

    def create_portfolio(self, session, *, name, description, base_currency, holdings):
        pid = self._next_pid
        self._next_pid += 1
        p = SimpleNamespace(
            id=pid,
            name=name.strip(),
            description=description,
            base_currency=base_currency,
            is_active=True,
            created_at_utc=self.now,
            updated_at_utc=self.now,
            holdings=[],
        )
        for eid, pct, notes in holdings:
            hid = self._next_hid
            self._next_hid += 1
            p.holdings.append(
                SimpleNamespace(
                    id=hid,
                    portfolio_id=pid,
                    entity_id=eid,
                    allocation_pct=pct,
                    notes=notes,
                    created_at_utc=self.now,
                    updated_at_utc=self.now,
                    entity=self.entities[eid],
                )
            )
        self.portfolios[pid] = p
        return p

    def replace_holdings(self, session, portfolio, holdings):
        if self.fail_on_replace:
            raise RuntimeError("Simulated DB failure during holdings replacement")
        new_list = []
        for eid, pct, notes in holdings:
            hid = self._next_hid
            self._next_hid += 1
            new_list.append(
                SimpleNamespace(
                    id=hid,
                    portfolio_id=portfolio.id,
                    entity_id=eid,
                    allocation_pct=pct,
                    notes=notes,
                    created_at_utc=self.now,
                    updated_at_utc=self.now,
                    entity=self.entities[eid],
                )
            )
        portfolio.holdings = new_list
        return portfolio

    def get_holding(self, session, portfolio_id, holding_id):
        p = self.portfolios.get(portfolio_id)
        if not p:
            return None
        for h in p.holdings:
            if h.id == holding_id:
                return h
        return None

    def add_holding(self, session, portfolio_id, *, entity_id, allocation_pct, notes):
        hid = self._next_hid
        self._next_hid += 1
        h = SimpleNamespace(
            id=hid,
            portfolio_id=portfolio_id,
            entity_id=entity_id,
            allocation_pct=allocation_pct,
            notes=notes,
            created_at_utc=self.now,
            updated_at_utc=self.now,
            entity=self.entities[entity_id],
        )
        self.portfolios[portfolio_id].holdings.append(h)
        return h

    def delete_holding(self, session, holding):
        p = self.portfolios[holding.portfolio_id]
        p.holdings = [h for h in p.holdings if h.id != holding.id]

    def delete_portfolio(self, session, portfolio):
        self.portfolios.pop(portfolio.id, None)

    def load_events_for_exposure(self, session):
        return self.events, self.event_entities, self.event_evidences


def test_allocation_validation_duplicates_and_rollback() -> None:
    repo = _InMemoryPortfolioRepo()
    svc = PortfolioManagementService(repository=repo)  # type: ignore[arg-type]
    session = _MockSession()

    # Rejects sum != 100%
    with pytest.raises(PortfolioValidationError, match="100.00%"):
        svc.create_portfolio(
            session,  # type: ignore[arg-type]
            PortfolioCreateRequest(
                name="Bad Sum",
                holdings=[
                    HoldingInput(entity_id=1, allocation_pct=40.0),
                    HoldingInput(entity_id=3, allocation_pct=40.0),
                ],
            ),
        )

    # Rejects duplicate company inside same portfolio
    with pytest.raises(PortfolioValidationError, match="Duplicate holding"):
        svc.create_portfolio(
            session,  # type: ignore[arg-type]
            PortfolioCreateRequest(
                name="Duplicate",
                holdings=[
                    HoldingInput(entity_id=1, allocation_pct=50.0),
                    HoldingInput(entity_id=1, allocation_pct=50.0),
                ],
            ),
        )

    # Rejects non-company regulator entity
    with pytest.raises(PortfolioValidationError, match="not holdable"):
        svc.create_portfolio(
            session,  # type: ignore[arg-type]
            PortfolioCreateRequest(
                name="Regulator Holding",
                holdings=[HoldingInput(entity_id=5, allocation_pct=100.0)],
            ),
        )

    # Accepts tolerance within +/-0.01% (e.g. 33.33 + 33.33 + 33.34 = 100.00, and 99.99)
    created = svc.create_portfolio(
        session,  # type: ignore[arg-type]
        PortfolioCreateRequest(
            name="Core Portfolio",
            holdings=[
                HoldingInput(entity_id=1, allocation_pct=59.99),
                HoldingInput(entity_id=3, allocation_pct=40.00),
            ],
        ),
    )
    assert created.total_allocation_pct == pytest.approx(99.99)
    assert session.committed == 1

    # Duplicate name conflict rolls back
    with pytest.raises(PortfolioConflictError):
        svc.create_portfolio(
            session,  # type: ignore[arg-type]
            PortfolioCreateRequest(
                name="Core Portfolio",
                holdings=[HoldingInput(entity_id=1, allocation_pct=100.0)],
            ),
        )
    assert session.rolled_back >= 1

    # Simulated DB error during replace_holdings triggers rollback
    repo.fail_on_replace = True
    with pytest.raises(RuntimeError, match="Simulated DB failure"):
        svc.replace_holdings(
            session,  # type: ignore[arg-type]
            created.id,
            ReplaceHoldingsRequest(holdings=[HoldingInput(entity_id=2, allocation_pct=100.0)]),
        )
    assert session.rolled_back >= 2

    # Single holding delete violating 100% total triggers validation error & rollback
    repo.fail_on_replace = False
    holding_id = created.holdings[0].id
    with pytest.raises(PortfolioValidationError, match="100.00%"):
        svc.delete_holding(session, created.id, holding_id)  # type: ignore[arg-type]


def test_portfolio_crud_lifecycle_and_api_routes() -> None:
    repo = _InMemoryPortfolioRepo()
    svc = PortfolioManagementService(repository=repo)  # type: ignore[arg-type]

    app.dependency_overrides[get_db] = lambda: _MockSession()
    app.dependency_overrides[portfolios_api._get_portfolio_service] = lambda: svc
    try:
        client = TestClient(app)

        # Canonical entities list excludes regulators
        ent_resp = client.get("/api/v1/portfolios/entities")
        assert ent_resp.status_code == 200
        assert all(e["entity_type"] == "company" for e in ent_resp.json())

        # Create portfolio -> 201
        create_resp = client.post(
            "/api/v1/portfolios",
            json={
                "name": "Alpha NIFTY Basket",
                "description": "IT and Financials",
                "holdings": [
                    {"entity_id": 1, "allocation_pct": 60.0},
                    {"entity_id": 3, "allocation_pct": 40.0},
                ],
            },
        )
        assert create_resp.status_code == 201
        pid = create_resp.json()["id"]

        # List portfolios
        list_resp = client.get("/api/v1/portfolios")
        assert list_resp.status_code == 200
        assert list_resp.json()["total"] == 1

        # Update metadata + holdings atomically
        patch_resp = client.patch(
            f"/api/v1/portfolios/{pid}",
            json={
                "name": "Updated Basket",
                "holdings": [
                    {"entity_id": 1, "allocation_pct": 50.0},
                    {"entity_id": 4, "allocation_pct": 50.0},
                ],
            },
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["name"] == "Updated Basket"

        # Invalid weight sum -> 422
        bad_resp = client.put(
            f"/api/v1/portfolios/{pid}/holdings",
            json={"holdings": [{"entity_id": 1, "allocation_pct": 80.0}]},
        )
        assert bad_resp.status_code == 422

        # Duplicate holding via POST -> 409
        dup_resp = client.post(
            f"/api/v1/portfolios/{pid}/holdings",
            json={"entity_id": 1, "allocation_pct": 10.0},
        )
        assert dup_resp.status_code == 409

        # Partial update on single holding violating 100% -> 422
        first_hid = patch_resp.json()["holdings"][0]["id"]
        bad_patch_h = client.patch(
            f"/api/v1/portfolios/{pid}/holdings/{first_hid}",
            json={"allocation_pct": 70.0},
        )
        assert bad_patch_h.status_code == 422

        # Delete -> 204 and subsequent GET -> 404
        del_resp = client.delete(f"/api/v1/portfolios/{pid}")
        assert del_resp.status_code == 204
        assert client.get(f"/api/v1/portfolios/{pid}").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_deterministic_exposure_direct_sector_ambiguous_and_deduplication() -> None:
    now = _ts()
    # Portfolio holds:
    # - INFY (id=1, Information Technology, 50%)
    # - HDFCBANK (id=3, Financial Services, 30%)
    # - TATAMOTORS (id=4, Automobile and Auto Components, 20%)
    portfolio = PortfolioDetailResponse(
        id=1,
        name="Test Exposure Portfolio",
        base_currency="INR",
        is_active=True,
        holdings_count=3,
        total_allocation_pct=100.0,
        created_at_utc=now,
        updated_at_utc=now,
        holdings=[
            PortfolioHoldingResponse(
                id=11,
                portfolio_id=1,
                entity_id=1,
                canonical_key="NSE:INFY",
                canonical_name="Infosys Limited",
                ticker="INFY",
                exchange="NSE",
                sector="Information Technology",
                allocation_pct=50.0,
                created_at_utc=now,
                updated_at_utc=now,
            ),
            PortfolioHoldingResponse(
                id=12,
                portfolio_id=1,
                entity_id=3,
                canonical_key="NSE:HDFCBANK",
                canonical_name="HDFC Bank Limited",
                ticker="HDFCBANK",
                exchange="NSE",
                sector="Financial Services",
                allocation_pct=30.0,
                created_at_utc=now,
                updated_at_utc=now,
            ),
            PortfolioHoldingResponse(
                id=13,
                portfolio_id=1,
                entity_id=4,
                canonical_key="NSE:TATAMOTORS",
                canonical_name="Tata Motors Limited",
                ticker="TATAMOTORS",
                exchange="NSE",
                sector="Automobile and Auto Components",
                allocation_pct=20.0,
                created_at_utc=now,
                updated_at_utc=now,
            ),
        ],
        sector_weights={
            "Automobile and Auto Components": 20.0,
            "Financial Services": 30.0,
            "Information Technology": 50.0,
        },
    )

    ent_infy = SimpleNamespace(
        id=1,
        canonical_key="NSE:INFY",
        canonical_name="Infosys Limited",
        ticker="INFY",
        entity_type="company",
        sector="Information Technology",
    )
    ent_tcs = SimpleNamespace(
        id=2,
        canonical_key="NSE:TCS",
        canonical_name="Tata Consultancy Services Limited",
        ticker="TCS",
        entity_type="company",
        sector="Information Technology",
    )
    ent_rbi = SimpleNamespace(
        id=5,
        canonical_key="REG:RBI",
        canonical_name="Reserve Bank of India",
        ticker=None,
        entity_type="regulator",
        sector="Monetary & Banking Regulation",
    )

    def _ev(eid: int, cat: str, headline: str, res_status: str = "resolved") -> SimpleNamespace:
        return SimpleNamespace(
            id=eid,
            event_category=cat,
            headline=headline,
            event_date_utc=now,
            extraction_confidence=0.85,
            factual_certainty="official_regulatory_disclosure",
            resolution_status=res_status,
            needs_review=res_status != "resolved",
            review_reason="Ambiguous entity mention" if res_status == "ambiguous" else None,
            evidence_count=1,
        )

    def _ee(
        eid: int,
        entity_id: int | None,
        mention: str,
        res_status: str,
        role: str = "primary_subject",
        method: str = "exact_alias",
        cands: str | None = None,
    ) -> SimpleNamespace:
        return SimpleNamespace(
            event_id=eid,
            entity_id=entity_id,
            mention_text=mention,
            resolution_status=res_status,
            relationship_role=role,
            match_method=method,
            candidate_entity_keys=cands,
        )

    def _evi(eid: int, nid: int, title: str, matched_terms: str = "earnings") -> SimpleNamespace:
        return SimpleNamespace(
            id=eid * 10,
            event_id=eid,
            news_item_id=nid,
            evidence_title=title,
            evidence_snippet="Supporting article excerpt",
            matched_terms=matched_terms,
            source_attribution="NSE RSS",
            published_at_utc=now,
            extraction_confidence=0.85,
            factual_certainty="official_regulatory_disclosure",
        )

    graphs = [
        # Event 1: Two INFY mentions in one event -> direct exposure must stay 50%, not 100%
        EventGraphInput(
            event=_ev(1, "earnings_financial_results", "Infosys reports strong quarterly revenue"),
            entities=[
                (_ee(1, 1, "Infosys Limited", "resolved", role="primary_subject"), ent_infy),
                (_ee(1, 1, "INFY", "resolved", role="mentioned_entity"), ent_infy),
            ],
            evidences=[(_evi(1, 101, "Infosys Filing"), "https://example.com/101")],
        ),
        # Event 2: Second event hitting INFY -> portfolio direct_exposure_pct stays 50%
        EventGraphInput(
            event=_ev(2, "contracts_orders", "Infosys wins cloud modernization contract"),
            entities=[(_ee(2, 1, "Infosys", "resolved"), ent_infy)],
            evidences=[(_evi(2, 102, "Infosys Contract"), "https://example.com/102")],
        ),
        # Event 3: Sibling company TCS (same IT sector as INFY) -> sector spillover on INFY
        EventGraphInput(
            event=_ev(3, "management_changes", "TCS appoints new CFO"),
            entities=[(_ee(3, 2, "TCS", "resolved"), ent_tcs)],
            evidences=[(_evi(3, 103, "TCS Update"), "https://example.com/103")],
        ),
        # Event 4: Validated RBI CRR/SLR banking policy -> sector match on HDFCBANK (30%)
        EventGraphInput(
            event=_ev(
                4,
                "macroeconomic_events",
                "Penal Interest on shortfall in CRR and SLR requirements - Change in Bank Rate",
            ),
            entities=[(_ee(4, 5, "RBI", "resolved", role="regulator"), ent_rbi)],
            evidences=[
                (
                    _evi(4, 104, "RBI Banking Release", matched_terms="monetary policy,crr,slr"),
                    "https://example.com/104",
                )
            ],
        ),
        # Event 5: Ambiguous "Tata" -> flagged only, NEVER counted in direct E
        EventGraphInput(
            event=_ev(
                5,
                "operations_disruptions",
                "Tata group plant faces brief stoppage",
                "ambiguous",
            ),
            entities=[
                (_ee(5, None, "Tata", "ambiguous", cands="NSE:TATAMOTORS,NSE:TATASTEEL"), None)
            ],
            evidences=[(_evi(5, 105, "Plant Report"), "https://example.com/105")],
        ),
        # Event 6: Unresolved non-NIFTY company -> flagged only, zero exposure
        EventGraphInput(
            event=_ev(
                6,
                "litigation_investigations",
                "Gammon India faces arbitration",
                "unresolved",
            ),
            entities=[(_ee(6, None, "Gammon India", "unresolved"), None)],
            evidences=[(_evi(6, 106, "Gammon Notice"), "https://example.com/106")],
        ),
    ]

    summary, all_events, companies = analyze_portfolio_exposure(portfolio, graphs)

    # Direct E = weight of uniquely matched direct holdings = INFY (50%)
    assert summary.direct_exposure_pct == pytest.approx(50.0)
    assert summary.direct_holding_count == 1
    assert summary.direct_event_count == 2

    # Sector exposure = INFY (50%, via TCS IT) + HDFCBANK (30%, via REG:RBI) = 80%
    assert summary.sector_exposure_pct == pytest.approx(80.0)
    assert summary.sector_holding_count == 2
    assert summary.sector_event_count == 2

    # Combined unique union weight = INFY (50%) + HDFCBANK (30%) = 80% (never double-counted > 100%)
    assert summary.unique_total_exposure_pct == pytest.approx(80.0)

    # Ambiguous & unresolved excluded from E; TATAMOTORS stays 0% direct
    assert summary.ambiguous_event_count == 1
    assert summary.unresolved_event_count == 1
    assert summary.ambiguous_relevant_event_count == 1
    assert "do not represent predicted asset losses" in summary.boundary_note.lower()

    comp_by_key = {c.canonical_key: c for c in companies}
    assert comp_by_key["NSE:INFY"].direct_event_count == 2
    assert comp_by_key["NSE:INFY"].sector_event_count == 1
    assert comp_by_key["NSE:INFY"].direct_exposure_pct == pytest.approx(50.0)
    assert comp_by_key["NSE:HDFCBANK"].has_sector_exposure is True
    assert comp_by_key["NSE:TATAMOTORS"].direct_exposure_pct == pytest.approx(0.0)
    assert comp_by_key["NSE:TATAMOTORS"].ambiguous_candidate_count == 1

    ev1 = next(e for e in all_events if e.event_id == 1)
    assert ev1.direct_exposure_pct == pytest.approx(50.0)  # not 100% despite 2 INFY mentions
    assert ev1.sector_exposure_pct == pytest.approx(0.0)  # no sector spillover on same event
    assert ev1.evidences[0].canonical_url == "https://example.com/101"


def test_exposure_endpoints_return_summary_events_and_companies() -> None:
    repo = _InMemoryPortfolioRepo()
    svc = PortfolioManagementService(repository=repo)  # type: ignore[arg-type]
    session = _MockSession()
    p = svc.create_portfolio(
        session,  # type: ignore[arg-type]
        PortfolioCreateRequest(
            name="Exposure Route Test",
            holdings=[
                HoldingInput(entity_id=1, allocation_pct=60.0),
                HoldingInput(entity_id=3, allocation_pct=40.0),
            ],
        ),
    )

    now = _ts()
    repo.events = [
        SimpleNamespace(
            id=21,
            event_category="macroeconomic_events",
            headline="Penal Interest on shortfall in CRR and SLR - Change in Bank Rate",
            event_date_utc=now,
            extraction_confidence=0.9,
            factual_certainty="official_regulatory_disclosure",
            resolution_status="resolved",
            needs_review=False,
            review_reason=None,
            evidence_count=1,
        )
    ]
    repo.event_entities = {
        21: [
            (
                SimpleNamespace(
                    event_id=21,
                    entity_id=5,
                    mention_text="RBI",
                    resolution_status="resolved",
                    relationship_role="regulator",
                    match_method="normalized_alias",
                    candidate_entity_keys=None,
                ),
                repo.entities[5],  # type: ignore[index]
            )
        ]
    }
    repo.event_evidences = {
        21: [
            (
                SimpleNamespace(
                    id=301,
                    event_id=21,
                    news_item_id=1,
                    evidence_title="RBI Press Release",
                    evidence_snippet="CRR and SLR requirements updated under monetary policy",
                    matched_terms="monetary policy,bank rate,crr,slr",
                    source_attribution="RBI RSS",
                    published_at_utc=now,
                    extraction_confidence=0.9,
                    factual_certainty="official_regulatory_disclosure",
                ),
                "https://rbi.org.in/example",
            )
        ]
    }

    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[portfolios_api._get_portfolio_service] = lambda: svc
    try:
        client = TestClient(app)
        exp_resp = client.get(f"/api/v1/portfolios/{p.id}/exposure")
        ev_resp = client.get(f"/api/v1/portfolios/{p.id}/exposure/events?exposure_type=sector")
        comp_resp = client.get(f"/api/v1/portfolios/{p.id}/exposure/companies")
    finally:
        app.dependency_overrides.clear()

    assert exp_resp.status_code == 200
    assert exp_resp.json()["sector_exposure_pct"] == pytest.approx(40.0)
    assert exp_resp.json()["direct_exposure_pct"] == pytest.approx(0.0)

    assert ev_resp.status_code == 200
    assert ev_resp.json()["total"] == 1
    assert ev_resp.json()["items"][0]["sector_holdings"][0]["ticker"] == "HDFCBANK"
    assert "matching_rationale" in ev_resp.json()["items"][0]["sector_holdings"][0]

    assert comp_resp.status_code == 200
    assert len(comp_resp.json()["companies"]) == 2


def test_regression_unrelated_rbi_and_passive_roles_produce_zero_exposure() -> None:
    now = _ts()
    portfolio = PortfolioDetailResponse(
        id=2,
        name="Regression Financials & IT",
        base_currency="INR",
        is_active=True,
        holdings_count=2,
        total_allocation_pct=100.0,
        created_at_utc=now,
        updated_at_utc=now,
        holdings=[
            PortfolioHoldingResponse(
                id=21,
                portfolio_id=2,
                entity_id=3,
                canonical_key="NSE:HDFCBANK",
                canonical_name="HDFC Bank Limited",
                ticker="HDFCBANK",
                exchange="NSE",
                sector="Financial Services",
                allocation_pct=60.0,
                created_at_utc=now,
                updated_at_utc=now,
            ),
            PortfolioHoldingResponse(
                id=22,
                portfolio_id=2,
                entity_id=1,
                canonical_key="NSE:INFY",
                canonical_name="Infosys Limited",
                ticker="INFY",
                exchange="NSE",
                sector="Information Technology",
                allocation_pct=40.0,
                created_at_utc=now,
                updated_at_utc=now,
            ),
        ],
        sector_weights={"Financial Services": 60.0, "Information Technology": 40.0},
    )

    ent_rbi = SimpleNamespace(
        id=5,
        canonical_key="REG:RBI",
        canonical_name="Reserve Bank of India",
        ticker=None,
        entity_type="regulator",
        sector="Monetary & Banking Regulation",
    )
    ent_hdfc = SimpleNamespace(
        id=3,
        canonical_key="NSE:HDFCBANK",
        canonical_name="HDFC Bank Limited",
        ticker="HDFCBANK",
        entity_type="company",
        sector="Financial Services",
    )

    def _ev(eid: int, cat: str, headline: str) -> SimpleNamespace:
        return SimpleNamespace(
            id=eid,
            event_category=cat,
            headline=headline,
            event_date_utc=now,
            extraction_confidence=0.8,
            factual_certainty="official_regulatory_disclosure",
            resolution_status="resolved",
            needs_review=False,
            review_reason=None,
            evidence_count=1,
        )

    def _evi(eid: int, title: str, terms: str) -> SimpleNamespace:
        return SimpleNamespace(
            id=eid * 10,
            event_id=eid,
            news_item_id=eid,
            evidence_title=title,
            evidence_snippet=title,
            matched_terms=terms,
            source_attribution="RBI RSS",
            published_at_utc=now,
            extraction_confidence=0.8,
            factual_certainty="official_regulatory_disclosure",
        )

    rbi_entity = lambda eid: SimpleNamespace(  # noqa: E731
        event_id=eid,
        entity_id=5,
        mention_text="Reserve Bank of India",
        resolution_status="resolved",
        relationship_role="regulator",
        match_method="normalized_alias",
        candidate_entity_keys=None,
    )

    unrelated_graphs = [
        # Targeted U.P. co-operative bank Section 35A direction -> must NOT hit HDFCBANK
        EventGraphInput(
            event=_ev(
                101,
                "regulatory_policy",
                "Directions under Section 35A - U.P Civil Secretariat Co-operative Bank Ltd.",
            ),
            entities=[(rbi_entity(101), ent_rbi)],
            evidences=[(_evi(101, "Co-operative Bank Direction", "regulation"), None)],
        ),
        # Payments Regulatory Board meeting
        EventGraphInput(
            event=_ev(102, "regulatory_policy", "Second Meeting of Payments Regulatory Board"),
            entities=[(rbi_entity(102), ent_rbi)],
            evidences=[(_evi(102, "PRB Meeting", "regulatory board"), None)],
        ),
        # Non-resident investment in debt instruments misclassified under M&A/earnings
        EventGraphInput(
            event=_ev(
                103,
                "earnings_financial_results",
                "RBI (Non-resident Investment in Debt Instruments) Directions, 2026",
            ),
            entities=[(rbi_entity(103), ent_rbi)],
            evidences=[(_evi(103, "Debt Directions", "regulation,rbi circular"), None)],
        ),
        # Sovereign Gold Bond redemption & Primary Dealers standing facility
        EventGraphInput(
            event=_ev(
                104,
                "macroeconomic_events",
                "Standing Liquidity Facility for Primary Dealers",
            ),
            entities=[(rbi_entity(104), ent_rbi)],
            evidences=[
                (
                    _evi(104, "Standing Liquidity Facility for Primary Dealers", "repo rate,mpc"),
                    None,
                )
            ],
        ),
        # Passive source/mentioned role on HDFCBANK -> NOT counted as explicitly affected direct hit
        EventGraphInput(
            event=_ev(105, "macroeconomic_events", "Industry report cites RBI data"),
            entities=[
                (
                    SimpleNamespace(
                        event_id=105,
                        entity_id=3,
                        mention_text="HDFC Bank",
                        resolution_status="resolved",
                        relationship_role="mentioned",
                        match_method="normalized_alias",
                        candidate_entity_keys=None,
                    ),
                    ent_hdfc,
                )
            ],
            evidences=[(_evi(105, "Report", "gdp growth"), None)],
        ),
    ]

    summary, all_events, companies = analyze_portfolio_exposure(portfolio, unrelated_graphs)
    assert summary.direct_exposure_pct == pytest.approx(0.0)
    assert summary.sector_exposure_pct == pytest.approx(0.0)
    assert summary.unique_total_exposure_pct == pytest.approx(0.0)
    assert summary.direct_event_count == 0
    assert summary.sector_event_count == 0
    assert all_events == []
    assert all(c.direct_event_count == 0 and c.sector_event_count == 0 for c in companies)


def test_regression_explicit_sector_validated_rbi_and_multiple_holdings_no_double_count() -> None:
    now = _ts()
    # Multi-holding portfolio across 2 sectors (25 + 15 IT = 40%, 35 + 25 Financials = 60%)
    portfolio = PortfolioDetailResponse(
        id=3,
        name="Multi-Holding Exposure Test",
        base_currency="INR",
        is_active=True,
        holdings_count=4,
        total_allocation_pct=100.0,
        created_at_utc=now,
        updated_at_utc=now,
        holdings=[
            PortfolioHoldingResponse(
                id=31,
                portfolio_id=3,
                entity_id=1,
                canonical_key="NSE:INFY",
                canonical_name="Infosys Limited",
                ticker="INFY",
                exchange="NSE",
                sector="Information Technology",
                allocation_pct=25.0,
                created_at_utc=now,
                updated_at_utc=now,
            ),
            PortfolioHoldingResponse(
                id=32,
                portfolio_id=3,
                entity_id=6,
                canonical_key="NSE:WIPRO",
                canonical_name="Wipro Limited",
                ticker="WIPRO",
                exchange="NSE",
                sector="Information Technology",
                allocation_pct=15.0,
                created_at_utc=now,
                updated_at_utc=now,
            ),
            PortfolioHoldingResponse(
                id=33,
                portfolio_id=3,
                entity_id=3,
                canonical_key="NSE:HDFCBANK",
                canonical_name="HDFC Bank Limited",
                ticker="HDFCBANK",
                exchange="NSE",
                sector="Financial Services",
                allocation_pct=35.0,
                created_at_utc=now,
                updated_at_utc=now,
            ),
            PortfolioHoldingResponse(
                id=34,
                portfolio_id=3,
                entity_id=7,
                canonical_key="NSE:ICICIBANK",
                canonical_name="ICICI Bank Limited",
                ticker="ICICIBANK",
                exchange="NSE",
                sector="Financial Services",
                allocation_pct=25.0,
                created_at_utc=now,
                updated_at_utc=now,
            ),
        ],
        sector_weights={"Financial Services": 60.0, "Information Technology": 40.0},
    )

    ent_infy = SimpleNamespace(
        id=1,
        canonical_key="NSE:INFY",
        canonical_name="Infosys Limited",
        ticker="INFY",
        entity_type="company",
        sector="Information Technology",
    )
    ent_rbi = SimpleNamespace(
        id=5,
        canonical_key="REG:RBI",
        canonical_name="Reserve Bank of India",
        ticker=None,
        entity_type="regulator",
        sector="Monetary & Banking Regulation",
    )
    ent_it_sector = SimpleNamespace(
        id=99,
        canonical_key="SECTOR:IT",
        canonical_name="IT Industry Association",
        ticker=None,
        entity_type="sector",
        sector="Information Technology",
    )

    def _ev(eid: int, cat: str, headline: str) -> SimpleNamespace:
        return SimpleNamespace(
            id=eid,
            event_category=cat,
            headline=headline,
            event_date_utc=now,
            extraction_confidence=0.88,
            factual_certainty="official_regulatory_disclosure",
            resolution_status="resolved",
            needs_review=False,
            review_reason=None,
            evidence_count=1,
        )

    def _evi(eid: int, title: str, terms: str) -> SimpleNamespace:
        return SimpleNamespace(
            id=eid * 10,
            event_id=eid,
            news_item_id=eid,
            evidence_title=title,
            evidence_snippet=f"Evidence for {title}",
            matched_terms=terms,
            source_attribution="Official RSS",
            published_at_utc=now,
            extraction_confidence=0.88,
            factual_certainty="official_regulatory_disclosure",
        )

    graphs = [
        # Event 201: Direct hit on INFY (25%). Sibling WIPRO (15%) gets IT sector spillover,
        # while INFY itself must NOT be double-counted in Event 201 sector_exposure_pct!
        EventGraphInput(
            event=_ev(201, "contracts_orders", "Infosys wins global banking deal"),
            entities=[
                (
                    SimpleNamespace(
                        event_id=201,
                        entity_id=1,
                        mention_text="Infosys",
                        resolution_status="resolved",
                        relationship_role="subject",
                        match_method="exact_alias",
                        candidate_entity_keys=None,
                    ),
                    ent_infy,
                )
            ],
            evidences=[(_evi(201, "Infosys Contract", "contract win"), "https://example.com/201")],
        ),
        # Event 202: Explicit affected_sector relationship on Information Technology -> hits both
        # INFY (25%) and WIPRO (15%)
        EventGraphInput(
            event=_ev(202, "regulatory_policy", "Data localization mandate for IT sector"),
            entities=[
                (
                    SimpleNamespace(
                        event_id=202,
                        entity_id=99,
                        mention_text="Information Technology sector",
                        resolution_status="resolved",
                        relationship_role="affected_sector",
                        match_method="sector_directive",
                        candidate_entity_keys=None,
                    ),
                    ent_it_sector,
                )
            ],
            evidences=[(_evi(202, "IT Directive", "regulation"), "https://example.com/202")],
        ),
        # Event 203: Validated RBI CRR & Bank Rate policy -> hits HDFCBANK (35%) + ICICIBANK (25%)
        EventGraphInput(
            event=_ev(203, "macroeconomic_events", "Change in CRR and Bank Rate"),
            entities=[
                (
                    SimpleNamespace(
                        event_id=203,
                        entity_id=5,
                        mention_text="RBI",
                        resolution_status="resolved",
                        relationship_role="regulator",
                        match_method="normalized_alias",
                        candidate_entity_keys=None,
                    ),
                    ent_rbi,
                )
            ],
            evidences=[
                (
                    _evi(203, "RBI Monetary Policy Statement", "crr,slr,bank rate,monetary policy"),
                    "https://rbi.org.in/203",
                )
            ],
        ),
    ]

    summary, all_events, companies = analyze_portfolio_exposure(portfolio, graphs)

    # Direct E = INFY (25%) only
    assert summary.direct_exposure_pct == pytest.approx(25.0)
    # Sector E = INFY (25%) + WIPRO (15%) + HDFCBANK (35%) + ICICIBANK (25%) = 100%
    assert summary.sector_exposure_pct == pytest.approx(100.0)
    # Combined unique union stays bounded at 100%, never >100%
    assert summary.unique_total_exposure_pct == pytest.approx(100.0)

    ev201 = next(e for e in all_events if e.event_id == 201)
    assert ev201.direct_exposure_pct == pytest.approx(25.0)
    assert ev201.sector_exposure_pct == pytest.approx(15.0)  # WIPRO only, not INFY
    assert ev201.direct_holdings[0].matching_rationale != ""
    assert ev201.sector_holdings[0].matching_rationale != ""
    assert len(ev201.evidences) == 1

    ev203 = next(e for e in all_events if e.event_id == 203)
    assert ev203.sector_exposure_pct == pytest.approx(60.0)
    assert {h.ticker for h in ev203.sector_holdings} == {"HDFCBANK", "ICICIBANK"}
    assert "macroeconomic_events" in ev203.sector_holdings[0].matching_rationale

    by_ticker = {c.ticker: c for c in companies}
    assert by_ticker["INFY"].direct_exposure_pct == pytest.approx(25.0)
    assert by_ticker["WIPRO"].direct_exposure_pct == pytest.approx(0.0)
    assert by_ticker["WIPRO"].sector_event_count == 2
    assert by_ticker["HDFCBANK"].sector_exposure_pct == pytest.approx(35.0)
    assert by_ticker["ICICIBANK"].sector_exposure_pct == pytest.approx(25.0)
