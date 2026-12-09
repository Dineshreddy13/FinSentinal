import math
import time as time_mod
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from app.integrations.common import (
    ProviderError,
    ProviderRateLimitError,
    ProviderResponseError,
    utc_now,
)
from app.integrations.market_data.base import MarketDataProvider
from app.integrations.market_data.models import OHLCVBar
from app.integrations.news.base import NewsProvider
from app.integrations.news.dedup import canonicalize_url
from app.integrations.news.models import NewsSearchQuery
from app.services.trading_calendar import NSETradingCalendar

IST = ZoneInfo("Asia/Kolkata")
NSE_OPEN_IST = time(9, 15)
NSE_CLOSE_IST = time(15, 30)


class ProviderAvailabilitySummary(BaseModel):
    """Availability, request count, and latency summary for one provider."""

    provider: str
    available: bool
    request_count: int = 0
    total_duration_ms: float = 0.0
    error: str | None = None


class HistoricalValidationResult(BaseModel):
    """Aggregated OHLCV & corporate-action validation summary for one symbol."""

    symbol: str
    passed: bool
    request_count: int
    duration_ms: float
    chunks_fetched: int
    coverage_from: date | None = None
    coverage_to: date | None = None
    bar_count: int = 0
    expected_weekdays_count: int = 0
    potential_missing_weekday_count: int = 0
    potential_missing_weekdays_sample: list[date] = Field(default_factory=list)
    calendar_supported: bool = False
    expected_trading_days_count: int = 0
    holidays_observed_count: int = 0
    observed_holidays_sample: list[date] = Field(default_factory=list)
    special_sessions_count: int = 0
    missing_special_sessions_count: int = 0
    missing_special_sessions_sample: list[date] = Field(default_factory=list)
    missing_trading_session_count: int = 0
    missing_trading_sessions_sample: list[date] = Field(default_factory=list)
    is_chronological: bool = True
    out_of_order_count: int = 0
    duplicate_date_count: int = 0
    missing_value_count: int = 0
    ohlc_violation_count: int = 0
    negative_volume_count: int = 0
    corporate_action_count: int = 0
    split_bonus_count: int = 0
    requires_adjustment_check: bool = True
    corporate_action_warning: str | None = None
    failures: list[str] = Field(default_factory=list)


class QuoteValidationResult(BaseModel):
    """Aggregated latest-quote validation and freshness summary for one symbol."""

    symbol: str
    passed: bool
    request_count: int
    duration_ms: float
    freshness_status: str
    source_timestamp_utc: datetime | None = None
    source_timestamp_raw: str | None = None
    retrieved_at_utc: datetime | None = None
    freshness_seconds: float | None = None
    is_stale: bool | None = None
    market_open_ist: bool = False
    failures: list[str] = Field(default_factory=list)


class GDELTQuerySummary(BaseModel):
    """Per-query execution summary without exposing raw article payloads."""

    query: str
    succeeded: bool
    duration_ms: float
    article_count: int = 0
    unique_canonical_urls: int = 0
    duplicate_url_count: int = 0
    invalid_url_count: int = 0
    missing_timestamp_count: int = 0
    missing_domain_count: int = 0
    error_type: str | None = None
    error_message: str | None = None


class GDELTValidationResult(BaseModel):
    """Aggregated GDELT news-discovery validation summary."""

    passed: bool
    provider_available: bool
    request_count: int
    total_duration_ms: float
    queries_executed: int
    total_articles: int = 0
    unique_canonical_urls: int = 0
    duplicate_url_count: int = 0
    invalid_url_count: int = 0
    missing_timestamp_count: int = 0
    missing_domain_count: int = 0
    rate_limited_count: int = 0
    non_json_error_count: int = 0
    query_summaries: list[GDELTQuerySummary] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)


class DataQualityValidationReport(BaseModel):
    """Milestone 2 consolidated data-quality and provider-feasibility report."""

    generated_at_utc: datetime
    overall_status: str
    provider_availability: list[ProviderAvailabilitySummary]
    nse_historical: list[HistoricalValidationResult]
    shared_missing_weekdays_across_symbols: list[date] = Field(default_factory=list)
    nse_quotes: list[QuoteValidationResult]
    gdelt_news: GDELTValidationResult | None = None
    known_limitations: list[str]


def is_valid_http_url(url: str) -> bool:
    """Return True when URL has http/https scheme and a valid host."""
    parts = urlsplit(url.strip())
    return parts.scheme.lower() in {"http", "https"} and bool(parts.netloc)


def is_nse_market_open_ist(reference_utc: datetime) -> bool:
    """Return True if reference timestamp falls in regular NSE CM hours (09:15-15:30 IST)."""
    ist_dt = reference_utc.astimezone(IST)
    if ist_dt.weekday() >= 5:
        return False
    current_time = ist_dt.time()
    return NSE_OPEN_IST <= current_time <= NSE_CLOSE_IST


def _weekdays_between(start: date, end: date) -> list[date]:
    if end < start:
        return []
    days: list[date] = []
    cursor = start
    while cursor <= end:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor += timedelta(days=1)
    return days


def _validate_ohlcv_bars(
    symbol: str,
    bars: list[OHLCVBar],
    *,
    request_count: int,
    duration_ms: float,
    chunks_fetched: int,
    ca_count: int,
    split_bonus_count: int,
    ca_warning: str | None,
    calendar: NSETradingCalendar | None = None,
    fail_on_missing_sessions: bool = False,
) -> tuple[HistoricalValidationResult, set[date]]:
    failures: list[str] = []
    if not bars:
        failures.append("No OHLCV bars returned across requested 6-month window.")
        return (
            HistoricalValidationResult(
                symbol=symbol,
                passed=False,
                request_count=request_count,
                duration_ms=duration_ms,
                chunks_fetched=chunks_fetched,
                corporate_action_count=ca_count,
                split_bonus_count=split_bonus_count,
                corporate_action_warning=ca_warning,
                failures=failures,
            ),
            set(),
        )

    out_of_order_count = 0
    for idx in range(len(bars) - 1):
        if bars[idx].trading_date > bars[idx + 1].trading_date:
            out_of_order_count += 1
    is_chronological = out_of_order_count == 0
    if not is_chronological:
        failures.append(f"Detected {out_of_order_count} out-of-order chronological transition(s).")

    date_counts = Counter(bar.trading_date for bar in bars)
    duplicate_date_count = sum(cnt - 1 for cnt in date_counts.values() if cnt > 1)
    if duplicate_date_count > 0:
        failures.append(f"Detected {duplicate_date_count} duplicate trading_date record(s).")

    missing_value_count = 0
    ohlc_violation_count = 0
    negative_volume_count = 0

    for bar in bars:
        prices = (bar.open, bar.high, bar.low, bar.close)
        if any(not math.isfinite(p) or p <= 0 for p in prices):
            missing_value_count += 1
            continue
        if bar.high < max(bar.open, bar.close, bar.low) or bar.low > min(
            bar.open, bar.close, bar.high
        ):
            ohlc_violation_count += 1
        if bar.volume < 0:
            negative_volume_count += 1

    if missing_value_count > 0:
        failures.append(
            f"Detected {missing_value_count} bar(s) with non-finite or <=0 OHLC values."
        )
    if ohlc_violation_count > 0:
        failures.append(f"Detected {ohlc_violation_count} bar(s) violating OHLC bounds.")
    if negative_volume_count > 0:
        failures.append(f"Detected {negative_volume_count} bar(s) with negative volume.")

    sorted_dates = sorted(date_counts.keys())
    coverage_from = sorted_dates[0]
    coverage_to = sorted_dates[-1]
    expected_weekdays = _weekdays_between(coverage_from, coverage_to)
    present_dates = set(sorted_dates)
    missing_weekdays = [d for d in expected_weekdays if d not in present_dates]

    active_calendar = calendar or NSETradingCalendar()
    cal_report = active_calendar.analyze_coverage(coverage_from, coverage_to, present_dates)
    if fail_on_missing_sessions and cal_report.missing_trading_sessions_count > 0:
        failures.append(
            f"Detected {cal_report.missing_trading_sessions_count} missing trading session(s) "
            "after excluding NSE holidays and weekends."
        )

    return (
        HistoricalValidationResult(
            symbol=symbol,
            passed=len(failures) == 0,
            request_count=request_count,
            duration_ms=round(duration_ms, 2),
            chunks_fetched=chunks_fetched,
            coverage_from=coverage_from,
            coverage_to=coverage_to,
            bar_count=len(bars),
            expected_weekdays_count=len(expected_weekdays),
            potential_missing_weekday_count=len(missing_weekdays),
            potential_missing_weekdays_sample=missing_weekdays[:15],
            calendar_supported=cal_report.calendar_supported,
            expected_trading_days_count=cal_report.expected_trading_days_count,
            holidays_observed_count=cal_report.observed_holidays_count,
            observed_holidays_sample=[h.holiday_date for h in cal_report.observed_holidays[:15]],
            special_sessions_count=cal_report.special_sessions_count,
            missing_special_sessions_count=len(cal_report.missing_special_sessions),
            missing_special_sessions_sample=[
                s.session_date for s in cal_report.missing_special_sessions[:15]
            ],
            missing_trading_session_count=cal_report.missing_trading_sessions_count,
            missing_trading_sessions_sample=cal_report.missing_trading_sessions[:15],
            is_chronological=is_chronological,
            out_of_order_count=out_of_order_count,
            duplicate_date_count=duplicate_date_count,
            missing_value_count=missing_value_count,
            ohlc_violation_count=ohlc_violation_count,
            negative_volume_count=negative_volume_count,
            corporate_action_count=ca_count,
            split_bonus_count=split_bonus_count,
            requires_adjustment_check=True,
            corporate_action_warning=ca_warning,
            failures=failures,
        ),
        set(missing_weekdays),
    )


async def validate_nse_historical_six_months(
    provider: MarketDataProvider,
    symbols: tuple[str, ...],
    *,
    months_per_chunk: int = 3,
    target_months: int = 6,
    calendar: NSETradingCalendar | None = None,
    fail_on_missing_sessions: bool = False,
) -> tuple[list[HistoricalValidationResult], list[date], ProviderAvailabilitySummary]:
    """Validate 6-month historical OHLCV and corporate actions for representative stocks."""
    chunk_target = max(1, math.ceil(target_months / months_per_chunk))
    results: list[HistoricalValidationResult] = []
    missing_sets: list[set[date]] = []
    total_requests = 0
    total_duration_ms = 0.0
    any_success = False
    last_error: str | None = None

    for raw_symbol in symbols:
        symbol = raw_symbol.strip().upper()
        req_count = 0
        started = time_mod.perf_counter()
        chunks_bars: list[list[OHLCVBar]] = []
        end_cursor = "today"
        seen_cursors: set[str] = set()
        ca_count = 0
        split_bonus_count = 0
        ca_warning: str | None = None

        try:
            for _ in range(chunk_target):
                if end_cursor in seen_cursors:
                    break
                seen_cursors.add(end_cursor)
                req_count += 1
                series = await provider.get_historical_ohlcv(
                    symbol,
                    months=months_per_chunk,
                    end_date=end_cursor,
                )
                chunks_bars.append(series.bars)
                if not series.next_end_date or series.next_end_date == end_cursor:
                    break
                end_cursor = series.next_end_date

            # Order oldest chunk -> newest chunk so chronological order is preserved
            ordered_bars: list[OHLCVBar] = []
            for chunk in reversed(chunks_bars):
                ordered_bars.extend(chunk)

            ca_from = (
                min(b.trading_date for b in ordered_bars).isoformat()
                if ordered_bars
                else (date.today() - timedelta(days=185)).isoformat()
            )
            ca_to = (
                max(b.trading_date for b in ordered_bars).isoformat()
                if ordered_bars
                else date.today().isoformat()
            )
            req_count += 1
            ca_series = await provider.get_corporate_actions(
                symbol,
                from_date=ca_from,
                to_date=ca_to,
            )
            ca_count = len(ca_series.actions)
            split_bonus_count = sum(
                1
                for act in ca_series.actions
                if act.action_type.upper() in {"SPLIT", "BONUS"} or act.adjustment_factor != 1.0
            )
            ca_warning = ca_series.warning

            elapsed_ms = (time_mod.perf_counter() - started) * 1000.0
            total_requests += req_count
            total_duration_ms += elapsed_ms
            any_success = True

            result, missing_set = _validate_ohlcv_bars(
                symbol,
                ordered_bars,
                request_count=req_count,
                duration_ms=elapsed_ms,
                chunks_fetched=len(chunks_bars),
                ca_count=ca_count,
                split_bonus_count=split_bonus_count,
                ca_warning=ca_warning,
                calendar=calendar,
                fail_on_missing_sessions=fail_on_missing_sessions,
            )
            results.append(result)
            missing_sets.append(missing_set)
        except ProviderError as exc:
            elapsed_ms = (time_mod.perf_counter() - started) * 1000.0
            total_requests += req_count
            total_duration_ms += elapsed_ms
            last_error = f"{type(exc).__name__}: {exc}"
            results.append(
                HistoricalValidationResult(
                    symbol=symbol,
                    passed=False,
                    request_count=req_count,
                    duration_ms=round(elapsed_ms, 2),
                    chunks_fetched=len(chunks_bars),
                    failures=[last_error],
                )
            )

    shared_missing = sorted(set.intersection(*missing_sets)) if len(missing_sets) >= 2 else []
    availability = ProviderAvailabilitySummary(
        provider="nse_mcp_bhavcopy",
        available=any_success,
        request_count=total_requests,
        total_duration_ms=round(total_duration_ms, 2),
        error=None if any_success else last_error,
    )
    return results, shared_missing, availability


async def validate_nse_latest_quotes(
    provider: MarketDataProvider,
    symbols: tuple[str, ...],
    *,
    stale_threshold_seconds: float = 900.0,
    reference_utc: datetime | None = None,
    fail_on_stale_always: bool = False,
) -> tuple[list[QuoteValidationResult], ProviderAvailabilitySummary]:
    """Validate quote timestamps, UTC conversion, and freshness for representative symbols."""
    results: list[QuoteValidationResult] = []
    total_requests = 0
    total_duration_ms = 0.0
    any_success = False
    last_error: str | None = None

    for raw_symbol in symbols:
        symbol = raw_symbol.strip().upper()
        started = time_mod.perf_counter()
        total_requests += 1
        try:
            quote = await provider.get_latest_quote(symbol)
            elapsed_ms = (time_mod.perf_counter() - started) * 1000.0
            total_duration_ms += elapsed_ms
            any_success = True

            now_utc = reference_utc if reference_utc is not None else utc_now()
            market_open = is_nse_market_open_ist(now_utc)
            failures: list[str] = []

            if not math.isfinite(quote.last_price) or quote.last_price <= 0:
                failures.append("Invalid or non-positive last_price on quote.")

            if quote.source_timestamp_utc is None:
                failures.append("Missing source_timestamp_utc on quote.")
                results.append(
                    QuoteValidationResult(
                        symbol=symbol,
                        passed=False,
                        request_count=1,
                        duration_ms=round(elapsed_ms, 2),
                        freshness_status="missing_timestamp",
                        source_timestamp_raw=quote.source_timestamp_raw,
                        retrieved_at_utc=quote.retrieved_at_utc,
                        market_open_ist=market_open,
                        failures=failures,
                    )
                )
                continue

            if quote.source_timestamp_utc.tzinfo != UTC:
                failures.append("source_timestamp_utc is not normalized to UTC.")
            if quote.retrieved_at_utc.tzinfo != UTC:
                failures.append("retrieved_at_utc is not normalized to UTC.")

            freshness_seconds = round((now_utc - quote.source_timestamp_utc).total_seconds(), 2)
            is_stale = freshness_seconds > stale_threshold_seconds

            if not is_stale:
                freshness_status = "fresh"
            elif market_open:
                freshness_status = "stale_during_market_hours"
                failures.append(
                    f"Quote age {freshness_seconds}s exceeds {stale_threshold_seconds}s "
                    "while NSE market is open."
                )
            else:
                freshness_status = "stale_market_closed"
                if fail_on_stale_always:
                    failures.append(
                        f"Quote age {freshness_seconds}s exceeds {stale_threshold_seconds}s."
                    )

            results.append(
                QuoteValidationResult(
                    symbol=symbol,
                    passed=len(failures) == 0,
                    request_count=1,
                    duration_ms=round(elapsed_ms, 2),
                    freshness_status=freshness_status,
                    source_timestamp_utc=quote.source_timestamp_utc,
                    source_timestamp_raw=quote.source_timestamp_raw,
                    retrieved_at_utc=quote.retrieved_at_utc,
                    freshness_seconds=freshness_seconds,
                    is_stale=is_stale,
                    market_open_ist=market_open,
                    failures=failures,
                )
            )
        except ProviderError as exc:
            elapsed_ms = (time_mod.perf_counter() - started) * 1000.0
            total_duration_ms += elapsed_ms
            last_error = f"{type(exc).__name__}: {exc}"
            results.append(
                QuoteValidationResult(
                    symbol=symbol,
                    passed=False,
                    request_count=1,
                    duration_ms=round(elapsed_ms, 2),
                    freshness_status="provider_error",
                    failures=[last_error],
                )
            )

    availability = ProviderAvailabilitySummary(
        provider="nse_mcp_cmmkt",
        available=any_success,
        request_count=total_requests,
        total_duration_ms=round(total_duration_ms, 2),
        error=None if any_success else last_error,
    )
    return results, availability


async def validate_gdelt_queries(
    provider: NewsProvider,
    queries: list[NewsSearchQuery],
) -> tuple[GDELTValidationResult, ProviderAvailabilitySummary]:
    """Validate GDELT news queries, UTC timestamps, URL metadata, and canonical duplicates."""
    query_summaries: list[GDELTQuerySummary] = []
    all_canonical_urls: list[str] = []
    total_articles = 0
    invalid_url_count = 0
    missing_ts_count = 0
    missing_domain_count = 0
    rate_limited_count = 0
    non_json_error_count = 0
    total_duration_ms = 0.0
    any_success = False
    failures: list[str] = []
    last_error: str | None = None

    for query in queries:
        started = time_mod.perf_counter()
        try:
            response = await provider.search_articles(query)
            elapsed_ms = (time_mod.perf_counter() - started) * 1000.0
            total_duration_ms += elapsed_ms
            any_success = True

            q_canonical: list[str] = []
            q_invalid_urls = 0
            q_missing_ts = 0
            q_missing_domain = 0

            for article in response.articles:
                if not is_valid_http_url(article.url):
                    q_invalid_urls += 1
                else:
                    q_canonical.append(canonicalize_url(article.url))

                if article.published_at_utc is None or article.published_at_utc.tzinfo != UTC:
                    q_missing_ts += 1
                if not article.domain:
                    q_missing_domain += 1

            q_unique = len(set(q_canonical))
            q_dups = len(q_canonical) - q_unique

            total_articles += len(response.articles)
            all_canonical_urls.extend(q_canonical)
            invalid_url_count += q_invalid_urls
            missing_ts_count += q_missing_ts
            missing_domain_count += q_missing_domain

            query_summaries.append(
                GDELTQuerySummary(
                    query=query.query,
                    succeeded=True,
                    duration_ms=round(elapsed_ms, 2),
                    article_count=len(response.articles),
                    unique_canonical_urls=q_unique,
                    duplicate_url_count=q_dups,
                    invalid_url_count=q_invalid_urls,
                    missing_timestamp_count=q_missing_ts,
                    missing_domain_count=q_missing_domain,
                )
            )
        except ProviderRateLimitError as exc:
            elapsed_ms = (time_mod.perf_counter() - started) * 1000.0
            total_duration_ms += elapsed_ms
            rate_limited_count += 1
            last_error = f"ProviderRateLimitError: {exc}"
            failures.append(f"Query {query.query!r} hit HTTP 429 rate limit.")
            query_summaries.append(
                GDELTQuerySummary(
                    query=query.query,
                    succeeded=False,
                    duration_ms=round(elapsed_ms, 2),
                    error_type="ProviderRateLimitError",
                    error_message=str(exc),
                )
            )
        except ProviderResponseError as exc:
            elapsed_ms = (time_mod.perf_counter() - started) * 1000.0
            total_duration_ms += elapsed_ms
            non_json_error_count += 1
            last_error = f"ProviderResponseError: {exc}"
            failures.append(f"Query {query.query!r} returned non-JSON/malformed response.")
            query_summaries.append(
                GDELTQuerySummary(
                    query=query.query,
                    succeeded=False,
                    duration_ms=round(elapsed_ms, 2),
                    error_type="ProviderResponseError",
                    error_message=str(exc),
                )
            )
        except ProviderError as exc:
            elapsed_ms = (time_mod.perf_counter() - started) * 1000.0
            total_duration_ms += elapsed_ms
            last_error = f"{type(exc).__name__}: {exc}"
            failures.append(f"Query {query.query!r} failed: {last_error}")
            query_summaries.append(
                GDELTQuerySummary(
                    query=query.query,
                    succeeded=False,
                    duration_ms=round(elapsed_ms, 2),
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                )
            )

    if invalid_url_count > 0:
        failures.append(f"Detected {invalid_url_count} article(s) with invalid URLs.")
    if missing_ts_count > 0:
        failures.append(f"Detected {missing_ts_count} article(s) missing UTC timestamps.")

    unique_total = len(set(all_canonical_urls))
    dup_total = len(all_canonical_urls) - unique_total
    req_count = len(queries)

    result = GDELTValidationResult(
        passed=any_success and len(failures) == 0,
        provider_available=any_success,
        request_count=req_count,
        total_duration_ms=round(total_duration_ms, 2),
        queries_executed=len(queries),
        total_articles=total_articles,
        unique_canonical_urls=unique_total,
        duplicate_url_count=dup_total,
        invalid_url_count=invalid_url_count,
        missing_timestamp_count=missing_ts_count,
        missing_domain_count=missing_domain_count,
        rate_limited_count=rate_limited_count,
        non_json_error_count=non_json_error_count,
        query_summaries=query_summaries,
        failures=failures,
    )
    availability = ProviderAvailabilitySummary(
        provider="gdelt_doc_v2",
        available=any_success,
        request_count=req_count,
        total_duration_ms=round(total_duration_ms, 2),
        error=None if any_success else last_error,
    )
    return result, availability


async def build_data_quality_report(
    market_provider: MarketDataProvider,
    news_provider: NewsProvider,
    *,
    symbols: tuple[str, ...] = ("RELIANCE", "TCS", "INFY"),
    news_queries: list[NewsSearchQuery] | None = None,
    quote_stale_threshold_seconds: float = 900.0,
) -> DataQualityValidationReport:
    """Run Milestone 2 provider-feasibility and data-quality validations."""
    effective_queries = news_queries or [
        NewsSearchQuery(query="Reliance Industries", max_records=5, timespan="7d"),
        NewsSearchQuery(query="Infosys", max_records=5, timespan="7d"),
    ]

    hist_results, shared_missing, bhav_avail = await validate_nse_historical_six_months(
        market_provider,
        symbols,
    )
    quote_results, cmmkt_avail = await validate_nse_latest_quotes(
        market_provider,
        symbols,
        stale_threshold_seconds=quote_stale_threshold_seconds,
    )
    gdelt_result, gdelt_avail = await validate_gdelt_queries(
        news_provider,
        effective_queries,
    )

    availabilities = [bhav_avail, cmmkt_avail, gdelt_avail]
    all_passed = (
        all(r.passed for r in hist_results)
        and all(r.passed for r in quote_results)
        and gdelt_result.passed
    )
    any_available = any(a.available for a in availabilities)

    if all_passed:
        overall_status = "passed"
    elif any_available:
        overall_status = "degraded"
    else:
        overall_status = "failed"

    return DataQualityValidationReport(
        generated_at_utc=utc_now(),
        overall_status=overall_status,
        provider_availability=availabilities,
        nse_historical=hist_results,
        shared_missing_weekdays_across_symbols=shared_missing,
        nse_quotes=quote_results,
        gdelt_news=gdelt_result,
        known_limitations=[
            (
                "Bhavcopy get_stock_history caps each call at 3 months; "
                "6-month coverage requires chaining next_end_date."
            ),
            (
                "Bhavcopy historical OHLCV prices are raw unadjusted prices; "
                "splits/bonuses require get_corporate_actions adjustment."
            ),
            (
                "NSE weekday gaps include official exchange holidays and are not "
                "assumed equivalent to weekends."
            ),
            (
                "CM Market quotes reflect last published session close outside "
                "09:15-15:30 IST trading hours."
            ),
            (
                "GDELT DOC 2.0 covers a ~3-month rolling window, caps maxrecords "
                "at 250, and throttles requests to <= 1 per 5 seconds."
            ),
            (
                "NSE data retention, redistribution, and commercial/model-training "
                "permissions remain unverified; NSE data must not be persisted."
            ),
        ],
    )
