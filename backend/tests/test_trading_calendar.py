import asyncio
from datetime import UTC, date, datetime

import pytest

from app.integrations.market_data.models import (
    CorporateActionSeries,
    HistoricalOHLCVSeries,
    MarketQuote,
    OHLCVBar,
)
from app.services.data_quality import validate_nse_historical_six_months
from app.services.trading_calendar import NSE_EQUITY_2026_METADATA, NSETradingCalendar

PREVIOUSLY_REPORTED_MISSING_WEEKDAYS = (
    date(2026, 6, 26),
    date(2026, 9, 14),
    date(2026, 10, 2),
    date(2026, 10, 20),
    date(2026, 11, 10),
    date(2026, 11, 24),
)


def test_calendar_metadata_and_all_six_reported_holidays() -> None:
    cal = NSETradingCalendar()
    assert cal.metadata == NSE_EQUITY_2026_METADATA
    assert cal.metadata.source_url.startswith("https://www.nseindia.com/")
    assert cal.metadata.verified_on == date(2026, 12, 9)

    for holiday_date in PREVIOUSLY_REPORTED_MISSING_WEEKDAYS:
        holiday = cal.get_holiday(holiday_date)
        assert holiday is not None, f"Expected official holiday on {holiday_date}"
        assert cal.is_trading_day(holiday_date) is False


def test_calendar_supports_muhurat_special_session_and_weekends() -> None:
    cal = NSETradingCalendar()
    # Sunday Nov 8, 2026 is Diwali Laxmi Pujan Muhurat Trading
    muhurat = date(2026, 11, 8)
    assert cal.is_weekend(muhurat) is True
    assert cal.get_special_session(muhurat) is not None
    assert cal.is_trading_day(muhurat) is True

    # Regular Sunday
    assert cal.is_trading_day(date(2026, 11, 15)) is False
    # Unsupported year raises ValueError rather than guessing
    with pytest.raises(ValueError, match="2027"):
        cal.is_trading_day(date(2027, 1, 26))


def test_calendar_distinguishes_holidays_from_missing_trading_sessions() -> None:
    cal = NSETradingCalendar()
    # Oct 1 (Thu) present, Oct 2 (Fri) Gandhi Jayanti holiday absent, Oct 5 (Mon) present
    report_clean = cal.analyze_coverage(
        date(2026, 10, 1),
        date(2026, 10, 5),
        present_dates={date(2026, 10, 1), date(2026, 10, 5)},
    )
    assert report_clean.calendar_supported is True
    assert report_clean.observed_holidays_count == 1
    assert report_clean.observed_holidays[0].holiday_date == date(2026, 10, 2)
    assert report_clean.missing_trading_sessions_count == 0

    # Omit Oct 1 (a real trading day) -> flagged as missing trading session
    report_gap = cal.analyze_coverage(
        date(2026, 10, 1),
        date(2026, 10, 5),
        present_dates={date(2026, 10, 5)},
    )
    assert report_gap.observed_holidays_count == 1
    assert report_gap.missing_trading_sessions_count == 1
    assert report_gap.missing_trading_sessions == [date(2026, 10, 1)]

    # 2026-11-08 Muhurat Trading special session absent must NOT count as missing regular session
    report_muhurat = cal.analyze_coverage(
        date(2026, 11, 6),
        date(2026, 11, 11),
        present_dates={date(2026, 11, 6), date(2026, 11, 9), date(2026, 11, 11)},
    )
    assert report_muhurat.observed_holidays_count == 1  # 2026-11-10 Diwali-Balipratipada
    assert report_muhurat.special_sessions_count == 1
    assert len(report_muhurat.missing_special_sessions) == 1
    assert report_muhurat.missing_special_sessions[0].session_date == date(2026, 11, 8)
    assert report_muhurat.missing_trading_sessions_count == 0


def test_historical_validation_passes_when_only_official_holidays_absent() -> None:
    now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    cal = NSETradingCalendar()
    expected_days = cal.expected_trading_days(date(2026, 6, 8), date(2026, 12, 9))
    bars = [
        OHLCVBar(
            symbol="RELIANCE",
            series="EQ",
            trading_date=d,
            open=100.0,
            high=102.0,
            low=99.0,
            close=101.0,
            volume=1000,
        )
        for d in expected_days
    ]

    class _Provider:
        async def get_historical_ohlcv(
            self,
            symbol: str,
            *,
            months: int = 1,
            end_date: str = "today",
        ):
            return HistoricalOHLCVSeries(
                symbol=symbol,
                from_date=expected_days[0],
                to_date=expected_days[-1],
                trading_days=len(bars),
                bars=bars,
                next_end_date=None,
                retrieved_at_utc=now,
            )

        async def get_latest_quote(self, symbol: str) -> MarketQuote:
            raise NotImplementedError

        async def get_corporate_actions(self, symbol: str, *, from_date=None, to_date=None):
            return CorporateActionSeries(
                symbol=symbol,
                from_date=expected_days[0],
                to_date=expected_days[-1],
                count=0,
                actions=[],
                retrieved_at_utc=now,
            )

    results, _, _ = asyncio.run(
        validate_nse_historical_six_months(
            _Provider(),
            ("RELIANCE",),
            fail_on_missing_sessions=True,
        )
    )
    res = results[0]
    assert res.passed is True
    assert res.calendar_supported is True
    assert res.holidays_observed_count == 6
    assert set(PREVIOUSLY_REPORTED_MISSING_WEEKDAYS) == set(res.observed_holidays_sample)
    assert res.missing_trading_session_count == 0
    assert res.missing_special_sessions_count == 0

    # Even if 2026-11-08 (Sunday Muhurat) is absent from Bhavcopy, regular session gaps remain 0
    bars_without_muhurat = [b for b in bars if b.trading_date != date(2026, 11, 8)]

    class _ProviderNoMuhurat(_Provider):
        async def get_historical_ohlcv(
            self,
            symbol: str,
            *,
            months: int = 1,
            end_date: str = "today",
        ):
            return HistoricalOHLCVSeries(
                symbol=symbol,
                from_date=expected_days[0],
                to_date=expected_days[-1],
                trading_days=len(bars_without_muhurat),
                bars=bars_without_muhurat,
                next_end_date=None,
                retrieved_at_utc=now,
            )

    res2, _, _ = asyncio.run(
        validate_nse_historical_six_months(
            _ProviderNoMuhurat(),
            ("RELIANCE",),
            fail_on_missing_sessions=True,
        )
    )
    assert res2[0].passed is True
    assert res2[0].missing_trading_session_count == 0
    assert res2[0].missing_special_sessions_count == 1
    assert res2[0].missing_special_sessions_sample == [date(2026, 11, 8)]
