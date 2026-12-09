from datetime import date, datetime

from pydantic import BaseModel, Field

from app.integrations.common import ProviderError, utc_now
from app.integrations.market_data.alpha_vantage import AlphaVantageAdapter
from app.integrations.market_data.base import MarketDataProvider
from app.integrations.market_data.models import OHLCVBar


class SymbolWeeklyEval(BaseModel):
    """Summary of Alpha Vantage weekly / weekly-adjusted evaluation for one symbol."""

    symbol: str
    weekly_available: bool
    weekly_adjusted_available: bool
    bar_count: int = 0
    earliest_date: date | None = None
    latest_date: date | None = None
    last_refreshed: date | None = None
    time_zone_raw: str | None = None
    has_dividend_events: bool = False
    error: str | None = None


class QuoteEval(BaseModel):
    """Summary of Alpha Vantage GLOBAL_QUOTE evaluation for one symbol."""

    symbol: str
    available: bool
    source_timestamp_raw: str | None = None
    source_timestamp_utc: datetime | None = None
    retrieved_at_utc: datetime | None = None
    freshness_seconds: float | None = None
    timestamp_precision: str = "date_only"
    error: str | None = None


class SymbolSearchEval(BaseModel):
    """Summary of Alpha Vantage SYMBOL_SEARCH for one keyword."""

    keyword: str
    available: bool
    match_count: int = 0
    matched_exchanges: list[str] = Field(default_factory=list)
    matched_symbols_sample: list[str] = Field(default_factory=list)
    error: str | None = None


class CrossExchangeComparison(BaseModel):
    """Deterministic close-price comparison between BSE (Alpha Vantage) and NSE (MCP)."""

    nse_symbol: str
    bse_symbol: str
    overlapping_dates_count: int
    earliest_overlap: date | None = None
    latest_overlap: date | None = None
    latest_overlap_bse_close: float | None = None
    latest_overlap_nse_close: float | None = None
    latest_overlap_diff_abs: float | None = None
    latest_overlap_diff_pct: float | None = None
    mean_abs_close_diff: float | None = None
    max_abs_close_diff: float | None = None
    mean_pct_diff: float | None = None
    max_pct_diff: float | None = None
    note: str = ""


class AlphaVantageFeasibilityReport(BaseModel):
    """Consolidated Milestone 5 Alpha Vantage feasibility and licensing report."""

    generated_at_utc: datetime
    api_key_configured: bool
    demo_mode_used: bool
    weekly_evaluations: list[SymbolWeeklyEval] = Field(default_factory=list)
    quote_evaluations: list[QuoteEval] = Field(default_factory=list)
    symbol_search_evaluations: list[SymbolSearchEval] = Field(default_factory=list)
    cross_exchange_comparisons: list[CrossExchangeComparison] = Field(default_factory=list)
    premium_vs_free_notes: list[str] = Field(default_factory=list)
    weekly_vs_daily_limitations: list[str] = Field(default_factory=list)
    licensing_findings: dict[str, str] = Field(default_factory=dict)
    recommended_strategy: str
    unresolved_limitations: list[str] = Field(default_factory=list)


def compare_bse_and_nse_prices(
    *,
    nse_symbol: str,
    bse_symbol: str,
    bse_bars: list[OHLCVBar],
    nse_bars: list[OHLCVBar],
) -> CrossExchangeComparison:
    """Compare overlapping daily/weekly close prices between BSE and NSE."""
    bse_by_date = {b.trading_date: b for b in bse_bars}
    nse_by_date = {b.trading_date: b for b in nse_bars}
    common_dates = sorted(set(bse_by_date) & set(nse_by_date))

    if not common_dates:
        return CrossExchangeComparison(
            nse_symbol=nse_symbol,
            bse_symbol=bse_symbol,
            overlapping_dates_count=0,
            note="No overlapping trading dates available between BSE and NSE series.",
        )

    abs_diffs: list[float] = []
    pct_diffs: list[float] = []
    for d in common_dates:
        bse_close = bse_by_date[d].close
        nse_close = nse_by_date[d].close
        diff = abs(bse_close - nse_close)
        abs_diffs.append(diff)
        if nse_close > 0:
            pct_diffs.append((diff / nse_close) * 100.0)

    latest_d = common_dates[-1]
    latest_bse = bse_by_date[latest_d].close
    latest_nse = nse_by_date[latest_d].close
    latest_diff = round(abs(latest_bse - latest_nse), 4)
    latest_pct = round((latest_diff / latest_nse) * 100.0, 4) if latest_nse > 0 else None

    return CrossExchangeComparison(
        nse_symbol=nse_symbol,
        bse_symbol=bse_symbol,
        overlapping_dates_count=len(common_dates),
        earliest_overlap=common_dates[0],
        latest_overlap=latest_d,
        latest_overlap_bse_close=latest_bse,
        latest_overlap_nse_close=latest_nse,
        latest_overlap_diff_abs=latest_diff,
        latest_overlap_diff_pct=latest_pct,
        mean_abs_close_diff=round(sum(abs_diffs) / len(abs_diffs), 4),
        max_abs_close_diff=round(max(abs_diffs), 4),
        mean_pct_diff=round(sum(pct_diffs) / len(pct_diffs), 4) if pct_diffs else None,
        max_pct_diff=round(max(pct_diffs), 4) if pct_diffs else None,
        note=(
            "BSE and NSE operate separate order books, liquidity pools, and closing auctions "
            "(VWAP last 30 min); cross-exchange prices must never be mixed silently in return "
            "or risk series."
        ),
    )


async def evaluate_alpha_vantage_feasibility(
    av_adapter: AlphaVantageAdapter,
    nse_adapter: MarketDataProvider | None = None,
    *,
    symbols: tuple[str, ...] = ("RELIANCE", "INFY", "TCS"),
) -> AlphaVantageFeasibilityReport:
    """Evaluate Alpha Vantage capabilities, freshness, and BSE/NSE differences."""
    has_key = av_adapter.has_api_key()
    weekly_evals: list[SymbolWeeklyEval] = []
    quote_evals: list[QuoteEval] = []
    search_evals: list[SymbolSearchEval] = []
    comparisons: list[CrossExchangeComparison] = []

    if has_key:
        for base_sym in symbols:
            bse_sym = f"{base_sym}.BSE"
            w_avail = False
            wa_avail = False
            bar_count = 0
            earliest = None
            latest = None
            last_ref = None
            tz_raw = None
            has_div = False
            err_msg = None
            bse_as_ohlcv: list[OHLCVBar] = []

            try:
                w = await av_adapter.get_weekly_ohlcv(bse_sym, adjusted=False)
                w_avail = True
                bar_count = len(w.bars)
                earliest = w.bars[0].trading_date if w.bars else None
                latest = w.bars[-1].trading_date if w.bars else None
                last_ref = w.last_refreshed
                tz_raw = w.time_zone_raw
                bse_as_ohlcv = [
                    OHLCVBar(
                        symbol=bse_sym,
                        trading_date=b.trading_date,
                        open=b.open,
                        high=b.high,
                        low=b.low,
                        close=b.close,
                        volume=b.volume,
                    )
                    for b in w.bars
                ]
            except ProviderError as exc:
                err_msg = f"{type(exc).__name__}: {exc}"

            try:
                wa = await av_adapter.get_weekly_ohlcv(bse_sym, adjusted=True)
                wa_avail = True
                has_div = any((b.dividend_amount or 0.0) > 0 for b in wa.bars)
            except ProviderError as exc:
                wa_msg = f"{type(exc).__name__}: {exc}"
                err_msg = f"{err_msg}; adjusted: {wa_msg}" if err_msg else wa_msg

            weekly_evals.append(
                SymbolWeeklyEval(
                    symbol=bse_sym,
                    weekly_available=w_avail,
                    weekly_adjusted_available=wa_avail,
                    bar_count=bar_count,
                    earliest_date=earliest,
                    latest_date=latest,
                    last_refreshed=last_ref,
                    time_zone_raw=tz_raw,
                    has_dividend_events=has_div,
                    error=err_msg,
                )
            )

            try:
                q = await av_adapter.get_latest_quote(bse_sym)
                freshness = (
                    round((q.retrieved_at_utc - q.source_timestamp_utc).total_seconds(), 2)
                    if q.source_timestamp_utc is not None
                    else None
                )
                quote_evals.append(
                    QuoteEval(
                        symbol=bse_sym,
                        available=True,
                        source_timestamp_raw=q.source_timestamp_raw,
                        source_timestamp_utc=q.source_timestamp_utc,
                        retrieved_at_utc=q.retrieved_at_utc,
                        freshness_seconds=freshness,
                    )
                )
            except ProviderError as exc:
                quote_evals.append(
                    QuoteEval(
                        symbol=bse_sym,
                        available=False,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )

            try:
                matches = await av_adapter.search_symbols(base_sym)
                search_evals.append(
                    SymbolSearchEval(
                        keyword=base_sym,
                        available=True,
                        match_count=len(matches),
                        matched_exchanges=sorted({m.region for m in matches if m.region}),
                        matched_symbols_sample=[m.symbol for m in matches[:5]],
                    )
                )
            except ProviderError as exc:
                search_evals.append(
                    SymbolSearchEval(
                        keyword=base_sym,
                        available=False,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )

            if nse_adapter is not None and bse_as_ohlcv:
                try:
                    nse_hist = await nse_adapter.get_historical_ohlcv(base_sym, months=3)
                    comparisons.append(
                        compare_bse_and_nse_prices(
                            nse_symbol=base_sym,
                            bse_symbol=bse_sym,
                            bse_bars=bse_as_ohlcv,
                            nse_bars=nse_hist.bars,
                        )
                    )
                except ProviderError as exc:
                    comparisons.append(
                        CrossExchangeComparison(
                            nse_symbol=base_sym,
                            bse_symbol=bse_sym,
                            overlapping_dates_count=0,
                            note=f"NSE comparison failed: {type(exc).__name__}: {exc}",
                        )
                    )
    else:
        # Honest no-key evaluation: only documented public `demo` URLs are callable.
        for base_sym in symbols:
            bse_sym = f"{base_sym}.BSE"
            weekly_evals.append(
                SymbolWeeklyEval(
                    symbol=bse_sym,
                    weekly_available=False,
                    weekly_adjusted_available=False,
                    error="ALPHA_VANTAGE_API_KEY not configured; weekly BSE query skipped.",
                )
            )
            quote_evals.append(
                QuoteEval(
                    symbol=bse_sym,
                    available=False,
                    error="ALPHA_VANTAGE_API_KEY not configured; GLOBAL_QUOTE skipped.",
                )
            )
            search_evals.append(
                SymbolSearchEval(
                    keyword=base_sym,
                    available=False,
                    error="ALPHA_VANTAGE_API_KEY not configured; SYMBOL_SEARCH skipped.",
                )
            )

        # Do not emit BSE/NSE comparison figures derived from unauthenticated `demo` data.
        comparisons.append(
            CrossExchangeComparison(
                nse_symbol="RELIANCE",
                bse_symbol="RELIANCE.BSE",
                overlapping_dates_count=0,
                note=(
                    "Unverified: ALPHA_VANTAGE_API_KEY is not configured; live BSE vs. NSE "
                    "price comparison cannot use demo data and remains unverified."
                ),
            )
        )

    return AlphaVantageFeasibilityReport(
        generated_at_utc=utc_now(),
        api_key_configured=has_key,
        demo_mode_used=not has_key,
        weekly_evaluations=weekly_evals,
        quote_evaluations=quote_evals,
        symbol_search_evaluations=search_evals,
        cross_exchange_comparisons=comparisons,
        premium_vs_free_notes=[
            "TIME_SERIES_DAILY_ADJUSTED is marked Premium in official Alpha Vantage docs.",
            (
                "TIME_SERIES_DAILY, TIME_SERIES_WEEKLY, TIME_SERIES_WEEKLY_ADJUSTED, "
                "GLOBAL_QUOTE, and SYMBOL_SEARCH are documented free endpoints capped at "
                "25 requests/day and 5 requests/minute."
            ),
            (
                "Educational/open-source unlimited request allowance requires explicit "
                "Alpha Vantage verification/approval and cannot be assumed."
            ),
        ],
        weekly_vs_daily_limitations=[
            (
                "Weekly sampling reduces sample size by ~5x (~52 vs ~252 obs/year), "
                "weakening covariance and tail-risk (VaR/ES) precision."
            ),
            "Weekly bars mask intra-week volatility spikes, drawdowns, and stop-loss breaches.",
            (
                "Weekly closing dates (last trading day of week) can misalign with "
                "corporate-action ex-dates or news publication timestamps."
            ),
            (
                "Weekly data is useful only for coarse long-horizon experiments, "
                "not daily portfolio-risk modeling."
            ),
        ],
        licensing_findings={
            "educational_eligibility": (
                "Support docs mention unlimited requests for verified open-source/educational "
                "projects, but approval is not automatic on a standard free key."
            ),
            "institutional_research": (
                "Terms of Service Section 2(a) restrict default access to private, individual, "
                "non-commercial use; corporate/organizational/advisory use is 'commercial use'."
            ),
            "storage_permissions": (
                "Private analytical caching is common for individual research, but bulk "
                "replication or multi-user database redistribution requires written approval."
            ),
            "redistribution_display": (
                "Public dashboards, multi-user SaaS, or indirect third-party access are prohibited "
                "under standard free/personal Terms of Service."
            ),
            "ai_inference": (
                "Individual research workflows (including MCP/LLM queries) are permitted "
                "privately; public-facing or commercial AI apps require a commercial license."
            ),
        },
        recommended_strategy=(
            "Do not adopt Alpha Vantage free tier as primary daily NIFTY 50 risk data (25 req/day "
            "cap, daily adjusted is Premium, BSE-only Indian tickers, and personal-only ToS). "
            "Keep Alpha Vantage as an optional cross-check adapter behind MarketDataProvider, "
            "keep NSE MCP non-persistent until NSE permissions are verified, and seek an "
            "officially licensed/approved academic market-data source before persisting equities."
        ),
        unresolved_limitations=[
            (
                "ALPHA_VANTAGE_API_KEY was not configured in environment; live BSE weekly, "
                "GLOBAL_QUOTE, SYMBOL_SEARCH, and BSE/NSE cross-exchange price comparison "
                "remain unverified."
            )
            if not has_key
            else "Live key configured; monitor 25 req/day quota.",
            "Alpha Vantage Meta Data hardcodes 'US/Eastern' even on RELIANCE.BSE responses.",
            (
                "Institutional/multi-user academic display and storage require written "
                "Alpha Vantage clearance."
            ),
        ],
    )
