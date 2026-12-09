import asyncio
from datetime import UTC, date, datetime

import httpx
import pytest

from app.core.config import Settings
from app.integrations.common import ProviderClientError, ProviderRateLimitError
from app.integrations.market_data import (
    AlphaVantageAdapter,
    CorporateActionSeries,
    HistoricalOHLCVSeries,
    MarketQuote,
    OHLCVBar,
)
from app.services.provider_feasibility import (
    compare_bse_and_nse_prices,
    evaluate_alpha_vantage_feasibility,
)


def _test_settings(*, api_key: str | None = "TEST_SECRET_KEY_VALUE") -> Settings:
    return Settings(
        alpha_vantage_api_key=api_key,  # type: ignore[arg-type]
        alpha_vantage_min_interval_seconds=0.0,
        provider_max_retries=1,
        provider_retry_base_delay_seconds=0.01,
    )


def test_alpha_vantage_requires_api_key_when_not_demo() -> None:
    adapter = AlphaVantageAdapter(_test_settings(api_key=None))
    with pytest.raises(ProviderClientError, match="ALPHA_VANTAGE_API_KEY is not configured"):
        asyncio.run(adapter.get_weekly_ohlcv("RELIANCE.BSE"))


def test_alpha_vantage_parses_weekly_and_weekly_adjusted_for_bse_symbols() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        fn = request.url.params["function"]
        sym = request.url.params["symbol"]
        if fn == "TIME_SERIES_WEEKLY":
            return httpx.Response(
                200,
                json={
                    "Meta Data": {
                        "1. Information": "Weekly Prices",
                        "2. Symbol": sym,
                        "3. Last Refreshed": "2026-12-08",
                        "4. Time Zone": "US/Eastern",
                    },
                    "Weekly Time Series": {
                        "2026-12-08": {
                            "1. open": "1320.0",
                            "2. high": "1340.0",
                            "3. low": "1310.0",
                            "4. close": "1326.5",
                            "5. volume": "977802",
                        }
                    },
                },
            )
        if fn == "TIME_SERIES_WEEKLY_ADJUSTED":
            return httpx.Response(
                200,
                json={
                    "Meta Data": {"2. Symbol": sym, "3. Last Refreshed": "2026-12-08"},
                    "Weekly Adjusted Time Series": {
                        "2026-12-08": {
                            "1. open": "1320.0",
                            "2. high": "1340.0",
                            "3. low": "1310.0",
                            "4. close": "1326.5",
                            "5. adjusted close": "1326.5",
                            "6. volume": "977802",
                            "7. dividend amount": "5.5000",
                        }
                    },
                },
            )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = AlphaVantageAdapter(_test_settings(), http_client=client)

    for sym in ("RELIANCE.BSE", "INFY.BSE", "TCS.BSE"):
        w = asyncio.run(adapter.get_weekly_ohlcv(sym, adjusted=False))
        assert w.symbol == sym
        assert w.last_refreshed == date(2026, 12, 8)
        assert w.bars[0].close == 1326.5

        wa = asyncio.run(adapter.get_weekly_ohlcv(sym, adjusted=True))
        assert wa.adjusted is True
        assert wa.bars[0].adjusted_close == 1326.5
        assert wa.bars[0].dividend_amount == 5.5

        ca = asyncio.run(adapter.get_corporate_actions(sym))
        assert ca.count == 1
        assert ca.actions[0].action_type == "DIVIDEND"


def test_alpha_vantage_parses_global_quote_and_symbol_search() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        fn = request.url.params["function"]
        if fn == "GLOBAL_QUOTE":
            return httpx.Response(
                200,
                json={
                    "Global Quote": {
                        "01. symbol": "INFY.BSE",
                        "02. open": "1240.0",
                        "03. high": "1258.0",
                        "04. low": "1235.0",
                        "05. price": "1251.25",
                        "06. volume": "450000",
                        "07. latest trading day": "2026-12-08",
                        "08. previous close": "1230.0",
                        "09. change": "21.25",
                        "10. change percent": "1.7276%",
                    }
                },
            )
        if fn == "SYMBOL_SEARCH":
            return httpx.Response(
                200,
                json={
                    "bestMatches": [
                        {
                            "1. symbol": "INFY.BSE",
                            "2. name": "Infosys Limited",
                            "3. type": "Equity",
                            "4. region": "India/Bombay",
                            "5. marketOpen": "09:15",
                            "6. marketClose": "15:30",
                            "7. timezone": "UTC+05.5",
                            "8. currency": "INR",
                            "9. matchScore": "1.0000",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = AlphaVantageAdapter(_test_settings(), http_client=client)

    quote = asyncio.run(adapter.get_latest_quote("INFY.BSE"))
    assert quote.provider == "alpha_vantage"
    assert quote.last_price == 1251.25
    assert quote.pct_change == pytest.approx(1.7276)
    assert quote.source_timestamp_raw == "2026-12-08"
    assert quote.source_timestamp_utc == datetime(2026, 12, 8, 0, 0, tzinfo=UTC)

    matches = asyncio.run(adapter.search_symbols("INFY"))
    assert len(matches) == 1
    assert matches[0].symbol == "INFY.BSE"
    assert matches[0].region == "India/Bombay"
    assert matches[0].currency == "INR"


def test_alpha_vantage_distinguishes_premium_rate_limit_and_error_without_leaking_key() -> None:
    secret_key = "SUPER_SECRET_KEY_DO_NOT_LEAK"

    def make_client(payload: dict) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload))
        )

    # 1. Rate-limit Note -> ProviderRateLimitError
    rate_adapter = AlphaVantageAdapter(
        _test_settings(api_key=secret_key),
        http_client=make_client(
            {
                "Information": (
                    "Thank you for using Alpha Vantage! Our standard API rate limit "
                    f"is 25 requests per day. apikey={secret_key}"
                )
            }
        ),
    )
    with pytest.raises(ProviderRateLimitError) as exc_info:
        asyncio.run(rate_adapter.get_weekly_ohlcv("RELIANCE.BSE"))
    assert secret_key not in str(exc_info.value)

    # 2. Premium endpoint notice -> ProviderClientError (never retried)
    prem_adapter = AlphaVantageAdapter(
        _test_settings(api_key=secret_key),
        http_client=make_client(
            {
                "Information": (
                    "This is a premium endpoint. Subscribe to a premium plan for "
                    "TIME_SERIES_DAILY_ADJUSTED."
                )
            }
        ),
    )
    with pytest.raises(ProviderClientError, match="premium"):
        asyncio.run(prem_adapter.get_weekly_ohlcv("RELIANCE.BSE"))

    # 3. Invalid symbol Error Message -> ProviderClientError
    err_adapter = AlphaVantageAdapter(
        _test_settings(api_key=secret_key),
        http_client=make_client({"Error Message": "Invalid API call."}),
    )
    with pytest.raises(ProviderClientError, match="Invalid API call"):
        asyncio.run(err_adapter.get_weekly_ohlcv("BAD.BSE"))


def test_cross_exchange_comparison_and_feasibility_report() -> None:
    d1 = date(2026, 12, 4)
    d2 = date(2026, 12, 8)
    bse_bars = [
        OHLCVBar(
            symbol="RELIANCE.BSE",
            trading_date=d1,
            open=1336,
            high=1346,
            low=1322,
            close=1341.0,
            volume=500000,
        ),
        OHLCVBar(
            symbol="RELIANCE.BSE",
            trading_date=d2,
            open=1330,
            high=1341,
            low=1321,
            close=1326.5,
            volume=977802,
        ),
    ]
    nse_bars = [
        OHLCVBar(
            symbol="RELIANCE",
            trading_date=d1,
            open=1335,
            high=1345,
            low=1320,
            close=1340.0,
            volume=12000000,
        ),
        OHLCVBar(
            symbol="RELIANCE",
            trading_date=d2,
            open=1328,
            high=1340,
            low=1320,
            close=1327.1,
            volume=18000000,
        ),
    ]
    cmp = compare_bse_and_nse_prices(
        nse_symbol="RELIANCE",
        bse_symbol="RELIANCE.BSE",
        bse_bars=bse_bars,
        nse_bars=nse_bars,
    )
    assert cmp.overlapping_dates_count == 2
    assert cmp.latest_overlap == d2
    assert cmp.latest_overlap_diff_abs == pytest.approx(0.6)
    assert "separate order books" in cmp.note

    # Mock full feasibility evaluation with API key present
    def av_handler(request: httpx.Request) -> httpx.Response:
        fn = request.url.params["function"]
        sym = request.url.params.get("symbol", "")
        if fn == "TIME_SERIES_WEEKLY":
            return httpx.Response(
                200,
                json={
                    "Meta Data": {"3. Last Refreshed": "2026-12-08", "4. Time Zone": "US/Eastern"},
                    "Weekly Time Series": {
                        "2026-12-08": {
                            "1. open": "1330",
                            "2. high": "1341",
                            "3. low": "1321",
                            "4. close": "1326.5",
                            "5. volume": "977802",
                        }
                    },
                },
            )
        if fn == "TIME_SERIES_WEEKLY_ADJUSTED":
            return httpx.Response(
                200,
                json={
                    "Meta Data": {"3. Last Refreshed": "2026-12-08"},
                    "Weekly Adjusted Time Series": {
                        "2026-12-08": {
                            "1. open": "1330",
                            "2. high": "1341",
                            "3. low": "1321",
                            "4. close": "1326.5",
                            "5. adjusted close": "1326.5",
                            "6. volume": "977802",
                            "7. dividend amount": "0.0",
                        }
                    },
                },
            )
        if fn == "GLOBAL_QUOTE":
            return httpx.Response(
                200,
                json={
                    "Global Quote": {
                        "01. symbol": sym,
                        "05. price": "1326.5",
                        "07. latest trading day": "2026-12-08",
                    }
                },
            )
        if fn == "SYMBOL_SEARCH":
            kw = request.url.params["keywords"]
            return httpx.Response(
                200,
                json={
                    "bestMatches": [
                        {
                            "1. symbol": f"{kw}.BSE",
                            "2. name": "Co",
                            "3. type": "Equity",
                            "4. region": "India/Bombay",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    class _MockNSE:
        async def get_historical_ohlcv(
            self,
            symbol: str,
            *,
            months: int = 1,
            end_date: str = "today",
        ):
            return HistoricalOHLCVSeries(
                symbol=symbol,
                from_date=d2,
                to_date=d2,
                trading_days=1,
                bars=[
                    OHLCVBar(
                        symbol=symbol,
                        trading_date=d2,
                        open=1328,
                        high=1340,
                        low=1320,
                        close=1327.1,
                        volume=18000000,
                    )
                ],
                retrieved_at_utc=datetime(2026, 12, 9, 12, 0, tzinfo=UTC),
            )

        async def get_latest_quote(self, symbol: str) -> MarketQuote:
            raise NotImplementedError

        async def get_corporate_actions(
            self,
            symbol: str,
            *,
            from_date=None,
            to_date=None,
        ) -> CorporateActionSeries:
            raise NotImplementedError

    client = httpx.AsyncClient(transport=httpx.MockTransport(av_handler))
    av = AlphaVantageAdapter(_test_settings(), http_client=client)
    report = asyncio.run(evaluate_alpha_vantage_feasibility(av, _MockNSE()))
    assert report.api_key_configured is True
    assert len(report.weekly_evaluations) == 3
    assert all(
        e.weekly_available and e.weekly_adjusted_available for e in report.weekly_evaluations
    )
    assert len(report.cross_exchange_comparisons) == 3
    assert all(c.overlapping_dates_count == 1 for c in report.cross_exchange_comparisons)


def test_feasibility_report_without_key_marks_bse_nse_comparison_unverified() -> None:
    av = AlphaVantageAdapter(_test_settings(api_key=None))
    report = asyncio.run(evaluate_alpha_vantage_feasibility(av, nse_adapter=None))
    assert report.api_key_configured is False
    assert len(report.cross_exchange_comparisons) == 1
    assert report.cross_exchange_comparisons[0].overlapping_dates_count == 0
    assert "Unverified" in report.cross_exchange_comparisons[0].note
