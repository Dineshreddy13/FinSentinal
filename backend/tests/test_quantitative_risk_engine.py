import asyncio
import math
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api import portfolios as portfolios_api
from app.api.schemas_portfolio import PortfolioDetailResponse, PortfolioHoldingResponse
from app.core.config import Settings
from app.db.session import get_db
from app.main import app
from app.services.portfolio_exposure import PortfolioManagementService
from app.services.risk_contracts import (
    AdjustmentBasis,
    AuthorizedPriceSeries,
    DataFrequency,
    HypotheticalScenarioInput,
    PriceObservation,
    RiskInsufficientDataError,
    RiskValidationError,
)
from app.services.risk_engine import (
    PortfolioRiskService,
    calculate_portfolio_risk_report,
    compute_log_returns,
    compute_simple_returns,
    evaluate_hypothetical_scenario,
)


def _synthetic_portfolio(
    weights: tuple[float, float] = (60.0, 40.0),
    *,
    currency: str = "INR",
) -> PortfolioDetailResponse:
    now = datetime(2026, 12, 10, 6, 0, tzinfo=UTC)
    return PortfolioDetailResponse(
        id=1,
        name="Synthetic Fixture Portfolio",
        base_currency=currency,
        is_active=True,
        holdings_count=2,
        total_allocation_pct=sum(weights),
        created_at_utc=now,
        updated_at_utc=now,
        holdings=[
            PortfolioHoldingResponse(
                id=11,
                portfolio_id=1,
                entity_id=1,
                canonical_key="NSE:ASSET_A",
                canonical_name="Synthetic Asset A Ltd",
                ticker="ASSET_A",
                exchange="NSE",
                sector="Information Technology",
                allocation_pct=weights[0],
                created_at_utc=now,
                updated_at_utc=now,
            ),
            PortfolioHoldingResponse(
                id=12,
                portfolio_id=1,
                entity_id=2,
                canonical_key="NSE:ASSET_B",
                canonical_name="Synthetic Asset B Ltd",
                ticker="ASSET_B",
                exchange="NSE",
                sector="Financial Services",
                allocation_pct=weights[1],
                created_at_utc=now,
                updated_at_utc=now,
            ),
        ],
        sector_weights={"Financial Services": weights[1], "Information Technology": weights[0]},
    )


def _synthetic_series(
    canonical_key: str,
    closes: list[float],
    *,
    dates: list[date] | None = None,
    exchange: str = "NSE",
    currency: str = "INR",
    frequency: DataFrequency = DataFrequency.DAILY,
    adjustment_basis: AdjustmentBasis = AdjustmentBasis.SPLIT_AND_DIVIDEND_ADJUSTED,
    entity_id: int | None = None,
) -> AuthorizedPriceSeries:
    start = date(2026, 1, 1)
    obs_dates = dates or [start + timedelta(days=i) for i in range(len(closes))]
    return AuthorizedPriceSeries(
        entity_id=entity_id,
        canonical_key=canonical_key,
        exchange=exchange,
        currency=currency,
        frequency=frequency,
        source="synthetic_unit_test_fixture",
        source_revision="fixture-v1",
        adjustment_basis=adjustment_basis,
        retrieved_at_utc=datetime(2026, 12, 10, 6, 0, tzinfo=UTC),
        observations=[
            PriceObservation(observation_date=dt, adjusted_close=px)
            for dt, px in zip(obs_dates, closes, strict=True)
        ],
    )


def test_input_contract_rejects_invalid_prices_dates_and_mixed_metadata() -> None:
    # Reject non-positive or non-finite prices
    with pytest.raises(ValidationError):
        PriceObservation(observation_date=date(2026, 1, 1), adjusted_close=0.0)
    with pytest.raises(ValidationError):
        PriceObservation(observation_date=date(2026, 1, 1), adjusted_close=float("nan"))

    # Reject duplicate or descending observation dates
    with pytest.raises(ValidationError, match="Duplicate observation_date"):
        _synthetic_series(
            "NSE:ASSET_A",
            [100.0, 101.0],
            dates=[date(2026, 1, 2), date(2026, 1, 2)],
        )
    with pytest.raises(ValidationError, match="strictly ascending"):
        _synthetic_series(
            "NSE:ASSET_A",
            [100.0, 101.0],
            dates=[date(2026, 1, 3), date(2026, 1, 2)],
        )

    portfolio = _synthetic_portfolio()
    s_a = _synthetic_series("NSE:ASSET_A", [100.0, 105.0, 102.0, 108.0])

    # Reject mixed exchanges
    with pytest.raises(RiskValidationError, match="Mixed exchanges"):
        calculate_portfolio_risk_report(
            portfolio,
            [s_a, _synthetic_series("NSE:ASSET_B", [50.0, 52.0, 51.0, 53.0], exchange="BSE")],
        )

    # Reject mixed currencies and base_currency mismatch
    with pytest.raises(RiskValidationError, match="Mixed currencies"):
        calculate_portfolio_risk_report(
            portfolio,
            [s_a, _synthetic_series("NSE:ASSET_B", [50.0, 52.0, 51.0, 53.0], currency="USD")],
        )
    with pytest.raises(RiskValidationError, match="base_currency"):
        calculate_portfolio_risk_report(
            _synthetic_portfolio(currency="INR"),
            [
                _synthetic_series("NSE:ASSET_A", [100.0, 102.0, 104.0], currency="USD"),
                _synthetic_series("NSE:ASSET_B", [50.0, 51.0, 52.0], currency="USD"),
            ],
        )

    # Reject incompatible frequencies & mixed adjustment bases
    with pytest.raises(RiskValidationError, match="Incompatible data frequencies"):
        calculate_portfolio_risk_report(
            portfolio,
            [
                s_a,
                _synthetic_series(
                    "NSE:ASSET_B", [50.0, 52.0, 51.0, 53.0], frequency=DataFrequency.WEEKLY
                ),
            ],
        )
    with pytest.raises(RiskValidationError, match="Mixed price adjustment bases"):
        calculate_portfolio_risk_report(
            portfolio,
            [
                s_a,
                _synthetic_series(
                    "NSE:ASSET_B",
                    [50.0, 52.0, 51.0, 53.0],
                    adjustment_basis=AdjustmentBasis.UNADJUSTED,
                ),
            ],
        )


def test_simple_log_returns_covariance_drawdown_sharpe_and_var_exact_math() -> None:
    prices_a = [100.0, 110.0, 99.0, 108.9, 103.455]
    prices_b = [200.0, 190.0, 209.0, 198.55, 208.4775]

    simple_a = compute_simple_returns(prices_a)
    log_a = compute_log_returns(prices_a)
    assert simple_a == pytest.approx([0.10, -0.10, 0.10, -0.05], abs=1e-9)
    assert log_a == pytest.approx([math.log(1.1), math.log(0.9), math.log(1.1), math.log(0.95)])

    portfolio = _synthetic_portfolio((60.0, 40.0))
    s_a = _synthetic_series("NSE:ASSET_A", prices_a, frequency=DataFrequency.MONTHLY)
    s_b = _synthetic_series("NSE:ASSET_B", prices_b, frequency=DataFrequency.MONTHLY)

    report = calculate_portfolio_risk_report(
        portfolio,
        [s_a, s_b],
        risk_free_rate_annual=0.06,
        var_confidence_level=0.75,
    )

    # Exact weighted portfolio returns: 0.6 * R_A + 0.4 * R_B
    # R_B = [-0.05, +0.10, -0.05, +0.05]
    # R_P = [0.06 - 0.02 = 0.04, -0.06 + 0.04 = -0.02, 0.06 - 0.02 = 0.04, -0.03 + 0.02 = -0.01]
    expected_rp = [0.04, -0.02, 0.04, -0.01]
    assert report.portfolio_simple_returns == pytest.approx(expected_rp, abs=1e-7)
    assert report.assumptions.annualization_factor == 12
    assert report.assumptions.return_observations == 4

    # Verify portfolio variance consistency: w^T * Sigma * w == sample variance(R_P)
    w = [0.6, 0.4]
    cov = report.period_covariance_matrix.values
    assert cov[0][1] == cov[1][0]
    w_sigma_w = sum(
        w[i] * w[j] * cov[i][j]  # type: ignore[operator]
        for i in range(2)
        for j in range(2)
    )
    assert w_sigma_w == pytest.approx(report.portfolio_metrics.period_volatility**2, abs=1e-8)

    # Verify negative correlation between alternating A & B
    corr = report.correlation_matrix.values
    assert corr[0][0] == pytest.approx(1.0)
    assert corr[1][1] == pytest.approx(1.0)
    assert corr[0][1] < -0.5  # type: ignore[operator]

    # Verify cumulative, annualized return, Sharpe, drawdown, VaR & CVaR
    wealth = 1.04 * 0.98 * 1.04 * 0.99
    assert report.portfolio_metrics.cumulative_return == pytest.approx(wealth - 1.0, abs=1e-6)
    expected_ann = wealth ** (12 / 4) - 1.0
    assert report.portfolio_metrics.annualized_return == pytest.approx(expected_ann, abs=1e-6)
    assert report.portfolio_metrics.max_drawdown <= -0.019
    assert report.portfolio_metrics.sharpe_ratio is not None

    # Sorted returns: [-0.02, -0.01, 0.04, 0.04], alpha=0.75 -> q=0.25 -> pos = 0.25 * 3 = 0.75
    # threshold = -0.02 + 0.75 * (-0.01 - (-0.02)) = -0.0125 -> VaR loss = 0.0125
    # tail <= -0.0125 is [-0.02] -> CVaR loss = 0.02
    assert report.portfolio_metrics.historical_var_loss == pytest.approx(0.0125, abs=1e-6)
    assert report.portfolio_metrics.conditional_var_loss == pytest.approx(0.02, abs=1e-6)
    assert (
        report.portfolio_metrics.conditional_var_loss
        >= report.portfolio_metrics.historical_var_loss
    )


def test_missing_observations_insufficient_samples_and_zero_variance_edge_cases() -> None:
    portfolio = _synthetic_portfolio((50.0, 50.0))

    # Missing dates aligned cleanly via inner intersection with explicit warning
    dates_a = [date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3), date(2026, 1, 4)]
    dates_b = [date(2026, 1, 1), date(2026, 1, 3), date(2026, 1, 4), date(2026, 1, 5)]
    s_a = _synthetic_series("NSE:ASSET_A", [100.0, 102.0, 104.0, 106.0], dates=dates_a)
    s_b = _synthetic_series("NSE:ASSET_B", [50.0, 51.0, 52.0, 53.0], dates=dates_b)
    aligned_rep = calculate_portfolio_risk_report(portfolio, [s_a, s_b])
    assert aligned_rep.assumptions.dropped_unaligned_dates_count == 2
    assert aligned_rep.assumptions.aligned_price_observations == 3
    assert any("unaligned" in w.lower() for w in aligned_rep.assumptions.warnings)

    # Insufficient aligned dates (< 3 common dates -> < 2 returns for ddof=1)
    with pytest.raises(RiskInsufficientDataError, match="Insufficient aligned price observations"):
        calculate_portfolio_risk_report(
            portfolio,
            [
                _synthetic_series("NSE:ASSET_A", [100.0, 101.0], dates=dates_a[:2]),
                _synthetic_series("NSE:ASSET_B", [50.0, 51.0], dates=dates_a[:2]),
            ],
        )

    # Missing series for a portfolio holding
    with pytest.raises(RiskInsufficientDataError, match="Missing authorized"):
        calculate_portfolio_risk_report(portfolio, [s_a])

    # Zero variance series: flat price -> volatility = 0.0, Sharpe = None, correlations = None
    flat_a = _synthetic_series("NSE:ASSET_A", [100.0, 100.0, 100.0, 100.0])
    flat_b = _synthetic_series("NSE:ASSET_B", [200.0, 200.0, 200.0, 200.0])
    zero_rep = calculate_portfolio_risk_report(portfolio, [flat_a, flat_b])
    assert zero_rep.portfolio_metrics.annualized_volatility == 0.0
    assert zero_rep.portfolio_metrics.sharpe_ratio is None
    assert zero_rep.portfolio_metrics.sharpe_undefined_reason is not None
    assert zero_rep.correlation_matrix.values[0][0] is None
    assert zero_rep.correlation_matrix.values[0][1] is None


def test_hypothetical_scenarios_and_provider_api_integration() -> None:
    portfolio = _synthetic_portfolio((60.0, 40.0))

    # Scenario calculation with ticker, default unshocked return, and unknown key diagnostic
    scenario = HypotheticalScenarioInput(
        scenario_name="Synthetic IT Drawdown Shock",
        description="Synthetic -15% shock on ASSET_A with flat ASSET_B",
        asset_shocks={"ASSET_A": -0.15, "UNKNOWN_CO": -0.30},
        default_unshocked_return=0.0,
    )
    res = evaluate_hypothetical_scenario(portfolio, scenario)
    assert res.estimated_portfolio_return == pytest.approx(-0.09, abs=1e-6)
    assert res.estimated_portfolio_return_pct == pytest.approx(-9.0, abs=1e-4)
    assert res.explicitly_shocked_weight_pct == pytest.approx(60.0)
    assert res.unshocked_weight_pct == pytest.approx(40.0)
    assert res.unknown_shock_keys == ["UNKNOWN_CO"]
    assert "not treated as financial loss estimates" in res.boundary_note.lower() or (
        "never treated as asset-loss predictions" in res.boundary_note.lower()
    )

    # Reject shock <= -100%
    with pytest.raises(ValidationError):
        HypotheticalScenarioInput(
            scenario_name="Impossible Drop",
            asset_shocks={"ASSET_A": -1.2},
        )

    # Provider interface integration (mocked async AuthorizedHistoricalPriceProvider)
    s_a = _synthetic_series("NSE:ASSET_A", [100.0, 102.0, 101.0, 105.0, 106.0])
    s_b = _synthetic_series("NSE:ASSET_B", [50.0, 49.0, 50.5, 51.0, 52.0])

    class _StubAuthorizedProvider:
        @property
        def provider_name(self) -> str:
            return "synthetic_provider"

        async def get_adjusted_price_series(
            self,
            canonical_keys,
            *,
            exchange,
            frequency,
            start_date=None,
            end_date=None,
        ):
            assert list(canonical_keys) == ["NSE:ASSET_A", "NSE:ASSET_B"]
            assert exchange == "NSE"
            return [s_a, s_b]

    class _StubPortfolioSvc(PortfolioManagementService):
        def get_portfolio_detail(self, session, portfolio_id):
            return portfolio

    risk_svc = PortfolioRiskService(
        portfolio_service=_StubPortfolioSvc(),
        settings=Settings(risk_free_rate_annual=0.05, risk_var_confidence_level=0.95),
    )

    provider_report = asyncio.run(
        risk_svc.calculate_from_provider(
            SimpleNamespace(),  # type: ignore[arg-type]
            1,
            _StubAuthorizedProvider(),
            exchange="NSE",
            frequency=DataFrequency.DAILY,
        )
    )
    assert provider_report.assumptions.risk_free_rate_annual == 0.05
    assert provider_report.assumptions.annualization_factor == 252

    # FastAPI stateless /risk & /scenarios endpoints via TestClient
    app.dependency_overrides[get_db] = lambda: SimpleNamespace()
    app.dependency_overrides[portfolios_api._get_risk_service] = lambda: risk_svc
    try:
        client = TestClient(app)
        risk_resp = client.post(
            "/api/v1/portfolios/1/risk",
            json={
                "price_series": [s_a.model_dump(mode="json"), s_b.model_dump(mode="json")],
                "risk_free_rate_annual": 0.06,
            },
        )
        assert risk_resp.status_code == 200
        assert risk_resp.json()["portfolio_metrics"]["sharpe_ratio"] is not None

        bad_risk_resp = client.post(
            "/api/v1/portfolios/1/risk",
            json={"price_series": [s_a.model_dump(mode="json")]},
        )
        assert bad_risk_resp.status_code == 422

        scen_resp = client.post(
            "/api/v1/portfolios/1/scenarios",
            json={"scenarios": [{"scenario_name": "Stress", "asset_shocks": {"ASSET_A": -0.10}}]},
        )
        assert scen_resp.status_code == 200
        assert scen_resp.json()["results"][0]["estimated_portfolio_return_pct"] == pytest.approx(
            -6.0
        )
    finally:
        app.dependency_overrides.clear()
