import math
from datetime import UTC, date, datetime

from sqlalchemy.orm import Session

from app.api.schemas_portfolio import PortfolioDetailResponse, PortfolioHoldingResponse
from app.core.config import Settings, get_settings
from app.integrations.market_data.base import AuthorizedHistoricalPriceProvider
from app.services.portfolio_exposure import PortfolioManagementService
from app.services.risk_contracts import (
    ANNUALIZATION_FACTORS,
    AssetReturnSeries,
    AuthorizedPriceSeries,
    DataFrequency,
    HypotheticalScenarioInput,
    NamedMatrix,
    PortfolioRiskMetrics,
    PortfolioRiskReport,
    PortfolioScenarioBatchResponse,
    RiskAssumptions,
    RiskInsufficientDataError,
    RiskValidationError,
    ScenarioAnalysisResult,
    ScenarioHoldingContribution,
)

_RISK_BOUNDARY_NOTE = (
    "Quantitative metrics are deterministic historical statistics computed strictly over "
    "validated adjusted price observations with fixed user-supplied portfolio weights. "
    "They do not optimize allocations, incorporate LLMs/sentiment, or predict future losses."
)

_SCENARIO_BOUNDARY_NOTE = (
    "Estimated scenario returns reflect arithmetic weighted sums of user-supplied hypothetical "
    "asset shocks under static portfolio weights. Event exposure percentages are structural "
    "overlap diagnostics and are never treated as asset-loss predictions."
)


def compute_simple_returns(prices: list[float]) -> list[float]:
    """Compute period simple returns R_t = (P_t / P_{t-1}) - 1."""
    if len(prices) < 2:
        raise RiskInsufficientDataError("At least 2 prices are required to compute returns.")
    returns: list[float] = []
    for prev, curr in zip(prices[:-1], prices[1:], strict=True):
        if prev <= 0.0 or curr <= 0.0 or not (math.isfinite(prev) and math.isfinite(curr)):
            raise RiskValidationError("Prices must be positive and finite.")
        returns.append((curr / prev) - 1.0)
    return returns


def compute_log_returns(prices: list[float]) -> list[float]:
    """Compute period logarithmic returns r_t = ln(P_t / P_{t-1})."""
    if len(prices) < 2:
        raise RiskInsufficientDataError("At least 2 prices are required to compute log returns.")
    returns: list[float] = []
    for prev, curr in zip(prices[:-1], prices[1:], strict=True):
        if prev <= 0.0 or curr <= 0.0 or not (math.isfinite(prev) and math.isfinite(curr)):
            raise RiskValidationError("Prices must be positive and finite.")
        returns.append(math.log(curr / prev))
    return returns


def _sample_mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _sample_covariance(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    if n < 2 or len(ys) != n:
        raise RiskInsufficientDataError("At least 2 return observations are required for ddof=1.")
    mx = _sample_mean(xs)
    my = _sample_mean(ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / (n - 1)


def _compute_drawdown_stats(
    returns: list[float],
    return_dates: list[date],
    start_date: date,
) -> tuple[float, date | None, date | None, date | None]:
    """Compute max drawdown (<= 0.0) and peak, trough, and recovery dates."""
    wealth = 1.0
    peak_wealth = 1.0
    peak_date = start_date

    max_dd = 0.0
    max_peak_date: date | None = start_date
    max_trough_date: date | None = start_date
    max_dd_peak_level = 1.0
    recovery_date: date | None = None
    recovered_after_max_trough = False

    for ret, dt in zip(returns, return_dates, strict=True):
        wealth *= 1.0 + ret
        if wealth >= peak_wealth:
            if not recovered_after_max_trough and max_dd < 0.0 and wealth >= max_dd_peak_level:
                recovery_date = dt
                recovered_after_max_trough = True
            peak_wealth = wealth
            peak_date = dt

        dd = (wealth / peak_wealth) - 1.0 if peak_wealth > 0.0 else 0.0
        if dd < max_dd:
            max_dd = dd
            max_peak_date = peak_date
            max_trough_date = dt
            max_dd_peak_level = peak_wealth
            recovery_date = None
            recovered_after_max_trough = False

    if max_dd == 0.0:
        return 0.0, None, None, None
    return max_dd, max_peak_date, max_trough_date, recovery_date


def _compute_historical_var_cvar(
    returns: list[float], confidence_level: float
) -> tuple[float, float, float, int]:
    """Return (var_loss, var_return_threshold, cvar_loss, tail_count) cleanly."""
    if not returns:
        raise RiskInsufficientDataError("Empty return series for VaR/CVaR.")
    sorted_r = sorted(returns)
    n = len(sorted_r)
    q = 1.0 - confidence_level
    pos = q * (n - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    frac = pos - lo
    threshold = sorted_r[lo] + frac * (sorted_r[hi] - sorted_r[lo])

    tail = [r for r in sorted_r if r <= threshold]
    if not tail:
        tail = [sorted_r[0]]
    var_loss = max(0.0, -threshold)
    cvar_loss = max(0.0, -_sample_mean(tail))
    return var_loss, threshold, cvar_loss, len(tail)


def _match_series_to_holdings(
    holdings: list[PortfolioHoldingResponse],
    series_list: list[AuthorizedPriceSeries],
) -> dict[int, AuthorizedPriceSeries]:
    """Validate 1-to-1 matching between portfolio holdings and price series."""
    by_entity_id: dict[int, AuthorizedPriceSeries] = {}
    by_key: dict[str, AuthorizedPriceSeries] = {}

    for series in series_list:
        if series.entity_id is not None:
            if series.entity_id in by_entity_id:
                raise RiskValidationError(
                    f"Duplicate price series provided for entity_id={series.entity_id}."
                )
            by_entity_id[series.entity_id] = series
        if series.canonical_key in by_key:
            raise RiskValidationError(
                f"Duplicate price series provided for canonical_key={series.canonical_key}."
            )
        by_key[series.canonical_key] = series

    matched: dict[int, AuthorizedPriceSeries] = {}
    missing: list[str] = []
    for h in holdings:
        found = by_entity_id.get(h.entity_id) or by_key.get(h.canonical_key.upper())
        if found is None:
            missing.append(h.canonical_key)
        else:
            matched[h.entity_id] = found

    if missing:
        raise RiskInsufficientDataError(
            f"Missing authorized historical price series for holding(s): {', '.join(missing)}."
        )
    return matched


def calculate_portfolio_risk_report(
    portfolio: PortfolioDetailResponse,
    price_series: list[AuthorizedPriceSeries],
    *,
    risk_free_rate_annual: float = 0.06,
    var_confidence_level: float = 0.95,
    min_return_observations: int = 2,
) -> PortfolioRiskReport:
    """Compute portfolio returns, covariance, correlation, VaR/CVaR, Sharpe, and drawdown."""
    if not portfolio.holdings:
        raise RiskValidationError("Portfolio contains no holdings.")

    matched = _match_series_to_holdings(portfolio.holdings, price_series)
    ordered_holdings = portfolio.holdings
    ordered_series = [matched[h.entity_id] for h in ordered_holdings]

    exchanges = {s.exchange for s in ordered_series}
    if len(exchanges) != 1:
        raise RiskValidationError(
            f"Mixed exchanges are disallowed in risk calculations: {sorted(exchanges)}."
        )

    currencies = {s.currency for s in ordered_series}
    if len(currencies) != 1:
        raise RiskValidationError(
            f"Mixed currencies are disallowed in risk calculations: {sorted(currencies)}."
        )
    currency = next(iter(currencies))
    if portfolio.base_currency and currency != portfolio.base_currency.strip().upper():
        raise RiskValidationError(
            f"Series currency '{currency}' conflicts with portfolio base_currency "
            f"'{portfolio.base_currency}'."
        )

    frequencies = {s.frequency for s in ordered_series}
    if len(frequencies) != 1:
        raise RiskValidationError(
            f"Incompatible data frequencies across holdings: {[f.value for f in frequencies]}."
        )
    frequency = next(iter(frequencies))
    ann_factor = ANNUALIZATION_FACTORS[frequency]

    bases = {s.adjustment_basis for s in ordered_series}
    if len(bases) != 1:
        raise RiskValidationError(
            f"Mixed price adjustment bases across holdings: {[b.value for b in bases]}."
        )
    adj_basis = next(iter(bases))

    # Align strictly on common observation dates across all holdings
    date_sets = [{obs.observation_date for obs in s.observations} for s in ordered_series]
    union_dates = set().union(*date_sets)
    common_dates = sorted(set.intersection(*date_sets))
    dropped_dates = len(union_dates) - len(common_dates)

    if len(common_dates) < (min_return_observations + 1):
        raise RiskInsufficientDataError(
            f"Insufficient aligned price observations: need at least {min_return_observations + 1}"
            f" common dates ({min_return_observations} returns), got {len(common_dates)}."
        )

    warnings: list[str] = []
    if dropped_dates > 0:
        warnings.append(
            f"Dropped {dropped_dates} unaligned date(s) absent from one or more holdings."
        )

    aligned_prices_by_holding: list[list[float]] = []
    asset_simple_returns: list[list[float]] = []
    asset_metrics: list[AssetReturnSeries] = []
    return_dates = common_dates[1:]
    t_count = len(return_dates)

    if t_count < 20:
        warnings.append(
            f"Small sample size ({t_count} aligned returns); empirical VaR/CVaR and covariance "
            "estimates carry high sampling uncertainty."
        )

    for holding, series in zip(ordered_holdings, ordered_series, strict=True):
        price_by_date = {obs.observation_date: obs.adjusted_close for obs in series.observations}
        aligned_prices = [price_by_date[dt] for dt in common_dates]
        aligned_prices_by_holding.append(aligned_prices)

        s_rets = compute_simple_returns(aligned_prices)
        l_rets = compute_log_returns(aligned_prices)
        asset_simple_returns.append(s_rets)

        cum_ret = (aligned_prices[-1] / aligned_prices[0]) - 1.0
        wealth_ratio = 1.0 + cum_ret
        ann_ret = (wealth_ratio ** (ann_factor / t_count) - 1.0) if wealth_ratio > 0.0 else None
        var_period = _sample_covariance(s_rets, s_rets)
        ann_vol = math.sqrt(max(0.0, var_period)) * math.sqrt(ann_factor)
        dd, pk_dt, tr_dt, _ = _compute_drawdown_stats(s_rets, return_dates, common_dates[0])

        asset_metrics.append(
            AssetReturnSeries(
                entity_id=holding.entity_id,
                canonical_key=holding.canonical_key,
                ticker=holding.ticker,
                allocation_pct=holding.allocation_pct,
                source=series.source,
                source_revision=series.source_revision,
                simple_returns=[round(r, 8) for r in s_rets],
                log_returns=[round(r, 8) for r in l_rets],
                cumulative_simple_return=round(cum_ret, 6),
                annualized_return=round(ann_ret, 6) if ann_ret is not None else None,
                annualized_volatility=round(ann_vol, 6),
                sample_period_variance=round(var_period, 10),
                max_drawdown=round(dd, 6),
                max_drawdown_peak_date=pk_dt,
                max_drawdown_trough_date=tr_dt,
            )
        )

    # Fixed-weight portfolio returns using persisted allocations (no optimization)
    weights = [h.allocation_pct / 100.0 for h in ordered_holdings]
    port_simple_returns: list[float] = []
    port_log_returns: list[float] = []
    for t_idx in range(t_count):
        rp = sum(weights[i] * asset_simple_returns[i][t_idx] for i in range(len(weights)))
        port_simple_returns.append(rp)
        if 1.0 + rp <= 0.0:
            raise RiskValidationError(
                f"Portfolio simple return <= -100% on {return_dates[t_idx]}; log return undefined."
            )
        port_log_returns.append(math.log(1.0 + rp))

    # Matrices
    k = len(ordered_holdings)
    labels = [h.canonical_key for h in ordered_holdings]
    period_cov_values: list[list[float | None]] = []
    ann_cov_values: list[list[float | None]] = []
    corr_values: list[list[float | None]] = []
    zero_var_assets: list[str] = []

    period_stds = [
        math.sqrt(max(0.0, _sample_covariance(asset_simple_returns[i], asset_simple_returns[i])))
        for i in range(k)
    ]
    for i in range(k):
        if period_stds[i] == 0.0:
            zero_var_assets.append(labels[i])

    for i in range(k):
        p_row: list[float | None] = []
        a_row: list[float | None] = []
        c_row: list[float | None] = []
        for j in range(k):
            cov_ij = _sample_covariance(asset_simple_returns[i], asset_simple_returns[j])
            p_row.append(round(cov_ij, 10))
            a_row.append(round(cov_ij * ann_factor, 10))
            denom = period_stds[i] * period_stds[j]
            if denom == 0.0:
                c_row.append(None)
            else:
                corr_val = max(-1.0, min(1.0, cov_ij / denom))
                c_row.append(round(corr_val, 6))
        period_cov_values.append(p_row)
        ann_cov_values.append(a_row)
        corr_values.append(c_row)

    if zero_var_assets:
        warnings.append(
            f"Zero variance detected for holding(s) {', '.join(zero_var_assets)}; "
            "correlations involving zero-variance assets are reported as null."
        )

    # Portfolio summary metrics
    cum_port_wealth = 1.0
    for rp in port_simple_returns:
        cum_port_wealth *= 1.0 + rp
    port_cum_return = cum_port_wealth - 1.0
    port_ann_return = (
        (cum_port_wealth ** (ann_factor / t_count) - 1.0) if cum_port_wealth > 0.0 else None
    )

    mean_p_simple = _sample_mean(port_simple_returns)
    mean_p_log = _sample_mean(port_log_returns)
    port_period_var = _sample_covariance(port_simple_returns, port_simple_returns)
    port_period_vol = math.sqrt(max(0.0, port_period_var))
    port_ann_vol = port_period_vol * math.sqrt(ann_factor)

    rf_period = (1.0 + risk_free_rate_annual) ** (1.0 / ann_factor) - 1.0
    if port_period_vol == 0.0:
        sharpe: float | None = None
        sharpe_reason: str | None = (
            "Sharpe ratio undefined because portfolio period return variance is zero."
        )
        warnings.append(sharpe_reason)
    else:
        sharpe = round(((mean_p_simple - rf_period) / port_period_vol) * math.sqrt(ann_factor), 6)
        sharpe_reason = None

    p_dd, p_pk_dt, p_tr_dt, p_rec_dt = _compute_drawdown_stats(
        port_simple_returns, return_dates, common_dates[0]
    )
    var_loss, var_thresh, cvar_loss, tail_cnt = _compute_historical_var_cvar(
        port_simple_returns, var_confidence_level
    )

    assumptions = RiskAssumptions(
        exchange=next(iter(exchanges)),
        currency=currency,
        frequency=frequency,
        annualization_factor=ann_factor,
        adjustment_basis=adj_basis,
        risk_free_rate_annual=risk_free_rate_annual,
        risk_free_rate_period=round(rf_period, 8),
        var_confidence_level=var_confidence_level,
        aligned_price_observations=len(common_dates),
        return_observations=t_count,
        dropped_unaligned_dates_count=dropped_dates,
        date_coverage_start=common_dates[0],
        date_coverage_end=common_dates[-1],
        variance_ddof=1,
        annualized_return_formula="(cumulative_wealth_ratio ** (N / T)) - 1",
        sharpe_formula="((mean_period_simple_return - rf_period) / period_vol) * sqrt(N)",
        var_cvar_formula=(
            "Historical empirical left-tail linear quantile (1 - alpha) on period simple returns; "
            "CVaR is negative mean of returns <= VaR threshold."
        ),
        warnings=warnings,
    )

    metrics = PortfolioRiskMetrics(
        cumulative_return=round(port_cum_return, 6),
        mean_period_simple_return=round(mean_p_simple, 8),
        mean_period_log_return=round(mean_p_log, 8),
        annualized_return=round(port_ann_return, 6) if port_ann_return is not None else None,
        period_volatility=round(port_period_vol, 8),
        annualized_volatility=round(port_ann_vol, 6),
        sharpe_ratio=sharpe,
        sharpe_undefined_reason=sharpe_reason,
        max_drawdown=round(p_dd, 6),
        max_drawdown_peak_date=p_pk_dt,
        max_drawdown_trough_date=p_tr_dt,
        max_drawdown_recovery_date=p_rec_dt,
        var_confidence_level=var_confidence_level,
        historical_var_loss=round(var_loss, 6),
        historical_var_return_threshold=round(var_thresh, 6),
        conditional_var_loss=round(cvar_loss, 6),
        conditional_var_tail_count=tail_cnt,
    )

    return PortfolioRiskReport(
        portfolio_id=portfolio.id,
        portfolio_name=portfolio.name,
        generated_at_utc=datetime.now(UTC),
        aligned_return_dates=return_dates,
        portfolio_simple_returns=[round(r, 8) for r in port_simple_returns],
        portfolio_log_returns=[round(r, 8) for r in port_log_returns],
        assumptions=assumptions,
        portfolio_metrics=metrics,
        asset_metrics=asset_metrics,
        period_covariance_matrix=NamedMatrix(labels=labels, values=period_cov_values),
        annualized_covariance_matrix=NamedMatrix(labels=labels, values=ann_cov_values),
        correlation_matrix=NamedMatrix(labels=labels, values=corr_values),
        boundary_note=_RISK_BOUNDARY_NOTE,
    )


def evaluate_hypothetical_scenario(
    portfolio: PortfolioDetailResponse,
    scenario: HypotheticalScenarioInput,
) -> ScenarioAnalysisResult:
    """Evaluate fixed-weight portfolio return under explicit user-supplied asset shocks."""
    if not portfolio.holdings:
        raise RiskValidationError("Portfolio contains no holdings.")

    key_to_entity: dict[str, int] = {}
    for h in portfolio.holdings:
        key_to_entity[h.canonical_key.upper()] = h.entity_id
        if h.ticker:
            key_to_entity[h.ticker.upper()] = h.entity_id

    resolved_shocks_by_entity: dict[int, float] = {}
    unknown_keys: list[str] = []

    for shock_key, shock_val in scenario.asset_shocks.items():
        norm_key = shock_key.strip().upper()
        eid = key_to_entity.get(norm_key)
        if eid is None:
            unknown_keys.append(norm_key)
            continue
        if eid in resolved_shocks_by_entity and not math.isclose(
            resolved_shocks_by_entity[eid], shock_val
        ):
            raise RiskValidationError(
                f"Conflicting shock values provided for the same holding (key={norm_key})."
            )
        resolved_shocks_by_entity[eid] = shock_val

    contributions: list[ScenarioHoldingContribution] = []
    est_return = 0.0
    shocked_weight_pct = 0.0
    unshocked_weight_pct = 0.0

    for h in portfolio.holdings:
        explicit = h.entity_id in resolved_shocks_by_entity
        applied = (
            resolved_shocks_by_entity[h.entity_id]
            if explicit
            else scenario.default_unshocked_return
        )
        contrib = (h.allocation_pct / 100.0) * applied
        est_return += contrib
        if explicit:
            shocked_weight_pct += h.allocation_pct
        else:
            unshocked_weight_pct += h.allocation_pct

        contributions.append(
            ScenarioHoldingContribution(
                entity_id=h.entity_id,
                canonical_key=h.canonical_key,
                ticker=h.ticker,
                allocation_pct=h.allocation_pct,
                applied_shock_return=round(applied, 6),
                weighted_contribution=round(contrib, 6),
                was_explicitly_shocked=explicit,
            )
        )

    assumptions = [
        "Static portfolio allocations applied without dynamic rebalancing or optimization.",
        (
            f"Unshocked holdings ({unshocked_weight_pct:.2f}% weight) assigned explicit default "
            f"return of {scenario.default_unshocked_return * 100:.2f}%."
        ),
        "Shocks represent exogenous hypothetical asset returns, not empirical forecasts or "
        "event exposure loss probabilities.",
    ]
    if unknown_keys:
        assumptions.append(
            f"Ignored {len(unknown_keys)} shock key(s) absent from portfolio: "
            f"{', '.join(sorted(unknown_keys))}."
        )

    return ScenarioAnalysisResult(
        portfolio_id=portfolio.id,
        portfolio_name=portfolio.name,
        scenario_name=scenario.scenario_name.strip(),
        description=scenario.description,
        estimated_portfolio_return=round(est_return, 6),
        estimated_portfolio_return_pct=round(est_return * 100.0, 4),
        explicitly_shocked_weight_pct=round(shocked_weight_pct, 4),
        unshocked_weight_pct=round(unshocked_weight_pct, 4),
        unknown_shock_keys=sorted(unknown_keys),
        holding_contributions=contributions,
        assumptions=assumptions,
        boundary_note=_SCENARIO_BOUNDARY_NOTE,
    )


class PortfolioRiskService:
    """Connects persisted fixed-weight portfolios to the deterministic quantitative risk engine."""

    def __init__(
        self,
        *,
        portfolio_service: PortfolioManagementService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._portfolios = portfolio_service or PortfolioManagementService()
        self._settings = settings or get_settings()

    def calculate_from_series(
        self,
        session: Session,
        portfolio_id: int,
        price_series: list[AuthorizedPriceSeries],
        *,
        risk_free_rate_annual: float | None = None,
        var_confidence_level: float | None = None,
    ) -> PortfolioRiskReport:
        """Load portfolio weights from PostgreSQL and compute deterministic risk metrics."""
        portfolio = self._portfolios.get_portfolio_detail(session, portfolio_id)
        rf = (
            risk_free_rate_annual
            if risk_free_rate_annual is not None
            else self._settings.risk_free_rate_annual
        )
        conf = (
            var_confidence_level
            if var_confidence_level is not None
            else self._settings.risk_var_confidence_level
        )
        return calculate_portfolio_risk_report(
            portfolio,
            price_series,
            risk_free_rate_annual=rf,
            var_confidence_level=conf,
        )

    async def calculate_from_provider(
        self,
        session: Session,
        portfolio_id: int,
        provider: AuthorizedHistoricalPriceProvider,
        *,
        exchange: str,
        frequency: DataFrequency,
        start_date: date | None = None,
        end_date: date | None = None,
        risk_free_rate_annual: float | None = None,
        var_confidence_level: float | None = None,
    ) -> PortfolioRiskReport:
        """Fetch authorized price series via replaceable provider interface without persisting."""
        portfolio = self._portfolios.get_portfolio_detail(session, portfolio_id)
        keys = [h.canonical_key for h in portfolio.holdings]
        series = await provider.get_adjusted_price_series(
            keys,
            exchange=exchange,
            frequency=frequency,
            start_date=start_date,
            end_date=end_date,
        )
        rf = (
            risk_free_rate_annual
            if risk_free_rate_annual is not None
            else self._settings.risk_free_rate_annual
        )
        conf = (
            var_confidence_level
            if var_confidence_level is not None
            else self._settings.risk_var_confidence_level
        )
        return calculate_portfolio_risk_report(
            portfolio,
            series,
            risk_free_rate_annual=rf,
            var_confidence_level=conf,
        )

    def run_scenarios(
        self,
        session: Session,
        portfolio_id: int,
        scenarios: list[HypotheticalScenarioInput],
    ) -> PortfolioScenarioBatchResponse:
        """Evaluate user-supplied hypothetical shocks using persisted portfolio weights."""
        portfolio = self._portfolios.get_portfolio_detail(session, portfolio_id)
        results = [evaluate_hypothetical_scenario(portfolio, sc) for sc in scenarios]
        return PortfolioScenarioBatchResponse(
            portfolio_id=portfolio.id,
            portfolio_name=portfolio.name,
            generated_at_utc=datetime.now(UTC),
            results=results,
        )
