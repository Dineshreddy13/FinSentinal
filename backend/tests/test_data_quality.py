import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest

from app.integrations.common import ProviderRateLimitError, ProviderResponseError
from app.integrations.market_data.models import (
    CorporateActionEvent,
    CorporateActionSeries,
    HistoricalOHLCVSeries,
    MarketQuote,
    OHLCVBar,
)
from app.integrations.news.models import NewsArticle, NewsSearchQuery, NewsSearchResponse
from app.services.data_quality import (
    build_data_quality_report,
    canonicalize_url,
    validate_gdelt_queries,
    validate_nse_historical_six_months,
    validate_nse_latest_quotes,
)


def _bar(symbol: str, d: date, close: float = 100.0, volume: int = 1000) -> OHLCVBar:
    return OHLCVBar(
        symbol=symbol,
        series="EQ",
        trading_date=d,
        open=close - 1.0,
        high=close + 2.0,
        low=close - 2.0,
        close=close,
        volume=volume,
    )


class _MockMarketProvider:
    def __init__(
        self,
        *,
        chunks_by_symbol: dict[str, dict[str, HistoricalOHLCVSeries]] | None = None,
        quotes_by_symbol: dict[str, MarketQuote | Exception] | None = None,
        cas_by_symbol: dict[str, CorporateActionSeries] | None = None,
    ) -> None:
        self._chunks = chunks_by_symbol or {}
        self._quotes = quotes_by_symbol or {}
        self._cas = cas_by_symbol or {}

    async def get_historical_ohlcv(
        self,
        symbol: str,
        *,
        months: int = 1,
        end_date: str = "today",
    ) -> HistoricalOHLCVSeries:
        return self._chunks[symbol][end_date]

    async def get_latest_quote(self, symbol: str) -> MarketQuote:
        item = self._quotes[symbol]
        if isinstance(item, Exception):
            raise item
        return item

    async def get_corporate_actions(
        self,
        symbol: str,
        *,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> CorporateActionSeries:
        if symbol in self._cas:
            return self._cas[symbol]
        return CorporateActionSeries(
            symbol=symbol,
            from_date=date(2026, 6, 8),
            to_date=date(2026, 12, 9),
            count=0,
            actions=[],
            retrieved_at_utc=datetime.now(UTC),
        )


class _MockNewsProvider:
    def __init__(self, responses: dict[str, NewsSearchResponse | Exception]) -> None:
        self._responses = responses

    async def search_articles(self, query: NewsSearchQuery) -> NewsSearchResponse:
        item = self._responses[query.query]
        if isinstance(item, Exception):
            raise item
        return item


def test_canonicalize_url_normalizes_host_trailing_slash_and_tracking_params() -> None:
    u1 = "HTTPS://WWW.Example.com:443/news/story/?utm_source=x&id=42&fbclid=abc#section"
    u2 = "https://example.com/news/story?id=42"
    assert canonicalize_url(u1) == canonicalize_url(u2)
    assert canonicalize_url(u1) == "https://example.com/news/story?id=42"


def test_historical_validation_chains_six_months_and_detects_shared_holiday() -> None:
    now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    chunks: dict[str, dict[str, HistoricalOHLCVSeries]] = {}

    # 2026-10-02 (Fri) omitted for all 3 stocks (holiday); 2026-09-10 (Thu) omitted only for TCS.
    for sym in ("RELIANCE", "TCS", "INFY"):
        older_dates = [date(2026, 6, 8), date(2026, 6, 9), date(2026, 6, 10)]
        newer_dates = [date(2026, 9, 9), date(2026, 9, 10), date(2026, 10, 1), date(2026, 10, 5)]
        if sym == "TCS":
            newer_dates.remove(date(2026, 9, 10))

        chunks[sym] = {
            "today": HistoricalOHLCVSeries(
                symbol=sym,
                from_date=newer_dates[0],
                to_date=newer_dates[-1],
                trading_days=len(newer_dates),
                bars=[_bar(sym, d) for d in newer_dates],
                next_end_date="2026-09-08",
                retrieved_at_utc=now,
            ),
            "2026-09-08": HistoricalOHLCVSeries(
                symbol=sym,
                from_date=older_dates[0],
                to_date=older_dates[-1],
                trading_days=len(older_dates),
                bars=[_bar(sym, d) for d in older_dates],
                next_end_date="2026-06-07",
                retrieved_at_utc=now,
            ),
        }

    cas = {
        "RELIANCE": CorporateActionSeries(
            symbol="RELIANCE",
            from_date=date(2026, 6, 8),
            to_date=date(2026, 10, 5),
            count=1,
            actions=[
                CorporateActionEvent(
                    ex_date=date(2026, 8, 1),
                    action_type="BONUS",
                    purpose="Bonus 1:1",
                    adjustment_factor=0.5,
                )
            ],
            retrieved_at_utc=now,
        )
    }

    provider = _MockMarketProvider(chunks_by_symbol=chunks, cas_by_symbol=cas)
    results, shared_missing, avail = asyncio.run(
        validate_nse_historical_six_months(provider, ("RELIANCE", "TCS", "INFY"))
    )

    assert avail.available is True
    assert avail.request_count == 9  # (2 history chunks + 1 CA call) * 3 stocks
    assert all(r.passed for r in results)
    assert all(r.chunks_fetched == 2 for r in results)
    assert results[0].split_bonus_count == 1
    assert date(2026, 10, 2) in shared_missing
    assert date(2026, 9, 10) not in shared_missing
    assert date(2026, 6, 13) not in shared_missing  # Saturday is never flagged as missing


def test_historical_validation_flags_order_duplicate_ohlc_and_volume_errors() -> None:
    now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    bad_bars = [
        _bar("RELIANCE", date(2026, 12, 8), close=100.0, volume=10),
        _bar("RELIANCE", date(2026, 12, 7), close=100.0, volume=10),  # out of order
        _bar("RELIANCE", date(2026, 12, 7), close=100.0, volume=-5),  # duplicate + negative vol
        OHLCVBar(
            symbol="RELIANCE",
            trading_date=date(2026, 12, 9),
            open=100.0,
            high=95.0,  # high < open/close violation
            low=90.0,
            close=102.0,
            volume=100,
        ),
    ]
    chunks = {
        "RELIANCE": {
            "today": HistoricalOHLCVSeries(
                symbol="RELIANCE",
                from_date=date(2026, 12, 7),
                to_date=date(2026, 12, 9),
                trading_days=4,
                bars=bad_bars,
                next_end_date=None,
                retrieved_at_utc=now,
            )
        }
    }

    provider = _MockMarketProvider(chunks_by_symbol=chunks)
    results, _, _ = asyncio.run(validate_nse_historical_six_months(provider, ("RELIANCE",)))
    res = results[0]
    assert res.passed is False
    assert res.is_chronological is False
    assert res.out_of_order_count == 1
    assert res.duplicate_date_count == 1
    assert res.ohlc_violation_count == 1
    assert res.negative_volume_count == 1


def test_quote_validation_handles_fresh_stale_and_missing_timestamp() -> None:
    # 2026-12-09 05:30 UTC == 11:00 IST (Wednesday, NSE market open)
    ref_open = datetime(2026, 12, 9, 5, 30, 0, tzinfo=UTC)
    quotes = {
        "RELIANCE": MarketQuote(
            symbol="RELIANCE",
            last_price=1325.0,
            source_timestamp_utc=ref_open - timedelta(seconds=60),
            source_timestamp_raw="2026-12-09 10:59:00",
            retrieved_at_utc=ref_open,
        ),
        "TCS": MarketQuote(
            symbol="TCS",
            last_price=3500.0,
            source_timestamp_utc=ref_open - timedelta(seconds=3600),
            source_timestamp_raw="2026-12-09 10:00:00",
            retrieved_at_utc=ref_open,
        ),
        "INFY": MarketQuote(
            symbol="INFY",
            last_price=1250.0,
            source_timestamp_utc=None,
            source_timestamp_raw=None,
            retrieved_at_utc=ref_open,
        ),
    }

    provider = _MockMarketProvider(quotes_by_symbol=quotes)
    results, avail = asyncio.run(
        validate_nse_latest_quotes(
            provider,
            ("RELIANCE", "TCS", "INFY"),
            stale_threshold_seconds=900.0,
            reference_utc=ref_open,
        )
    )
    assert avail.available is True
    assert results[0].passed is True
    assert results[0].freshness_status == "fresh"
    assert results[0].freshness_seconds == pytest.approx(60.0)

    assert results[1].passed is False
    assert results[1].is_stale is True
    assert results[1].freshness_status == "stale_during_market_hours"

    assert results[2].passed is False
    assert results[2].freshness_status == "missing_timestamp"


def test_gdelt_validation_detects_canonical_duplicates_and_errors() -> None:
    now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    q1 = NewsSearchQuery(query="Reliance Industries", max_records=5)
    q2 = NewsSearchQuery(query="TCS", max_records=5)
    q3 = NewsSearchQuery(query="INFY", max_records=5)

    responses: dict[str, NewsSearchResponse | Exception] = {
        "Reliance Industries": NewsSearchResponse(
            query="Reliance Industries",
            articles=[
                NewsArticle(
                    title="Article A",
                    url="https://www.example.com/news/1/?utm_source=rss",
                    domain="example.com",
                    published_at_utc=now,
                    source_timestamp_raw="20261209T120000Z",
                ),
                NewsArticle(
                    title="Article A duplicate",
                    url="https://example.com/news/1",
                    domain="example.com",
                    published_at_utc=now,
                    source_timestamp_raw="20261209T120000Z",
                ),
            ],
            total_returned=2,
            is_empty=False,
            retrieved_at_utc=now,
        ),
        "TCS": ProviderRateLimitError("HTTP 429 rate limited"),
        "INFY": ProviderResponseError("Non-JSON response"),
    }

    provider = _MockNewsProvider(responses)
    result, avail = asyncio.run(validate_gdelt_queries(provider, [q1, q2, q3]))
    assert avail.available is True
    assert result.passed is False
    assert result.total_articles == 2
    assert result.unique_canonical_urls == 1
    assert result.duplicate_url_count == 1
    assert result.rate_limited_count == 1
    assert result.non_json_error_count == 1


def test_build_data_quality_report_excludes_raw_payloads() -> None:
    now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    quote_now = datetime.now(UTC)
    chunks = {
        sym: {
            "today": HistoricalOHLCVSeries(
                symbol=sym,
                from_date=date(2026, 12, 8),
                to_date=date(2026, 12, 9),
                trading_days=2,
                bars=[_bar(sym, date(2026, 12, 8)), _bar(sym, date(2026, 12, 9))],
                next_end_date=None,
                retrieved_at_utc=now,
            )
        }
        for sym in ("RELIANCE", "TCS", "INFY")
    }
    quotes = {
        sym: MarketQuote(
            symbol=sym,
            last_price=1234.5,
            source_timestamp_utc=quote_now - timedelta(minutes=2),
            source_timestamp_raw=quote_now.isoformat(),
            retrieved_at_utc=quote_now,
        )
        for sym in ("RELIANCE", "TCS", "INFY")
    }
    news_provider = _MockNewsProvider(
        {
            "Reliance Industries": NewsSearchResponse(
                query="Reliance Industries",
                articles=[
                    NewsArticle(
                        title="Headline",
                        url="https://example.com/r",
                        domain="example.com",
                        published_at_utc=now,
                    )
                ],
                total_returned=1,
                is_empty=False,
                retrieved_at_utc=now,
            ),
            "Infosys": NewsSearchResponse(
                query="Infosys",
                articles=[],
                total_returned=0,
                is_empty=True,
                retrieved_at_utc=now,
            ),
        }
    )

    report = asyncio.run(
        build_data_quality_report(
            _MockMarketProvider(chunks_by_symbol=chunks, quotes_by_symbol=quotes),
            news_provider,
            quote_stale_threshold_seconds=900.0,
        )
    )
    assert report.overall_status == "passed"
    dumped = report.model_dump_json()
    assert '"bars"' not in dumped
    assert '"articles"' not in dumped
    assert "last_price" not in dumped
