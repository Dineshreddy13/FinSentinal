from datetime import date, timedelta

from pydantic import BaseModel, Field


class TradingHoliday(BaseModel):
    """Official exchange weekday trading holiday."""

    holiday_date: date
    description: str
    segment: str = "EQ"


class SpecialTradingSession(BaseModel):
    """Special exchange trading session (e.g., Diwali Muhurat Trading)."""

    session_date: date
    name: str
    notes: str | None = None


class TradingCalendarMetadata(BaseModel):
    """Provenance metadata for an exchange trading calendar."""

    exchange: str
    segment: str
    year: int
    circular_reference: str
    source_url: str
    verified_on: date


class CalendarCoverageReport(BaseModel):
    """Calendar-aware gap classification for a historical date range."""

    calendar_supported: bool
    exchange: str = "NSE"
    segment: str = "EQ"
    coverage_from: date
    coverage_to: date
    expected_trading_days_count: int
    observed_holidays_count: int = 0
    observed_holidays: list[TradingHoliday] = Field(default_factory=list)
    special_sessions_count: int = 0
    special_sessions: list[SpecialTradingSession] = Field(default_factory=list)
    missing_special_sessions: list[SpecialTradingSession] = Field(default_factory=list)
    missing_trading_sessions_count: int = 0
    missing_trading_sessions: list[date] = Field(default_factory=list)
    bars_on_holidays: list[date] = Field(default_factory=list)


NSE_EQUITY_2026_METADATA = TradingCalendarMetadata(
    exchange="NSE",
    segment="Capital Market (EQ)",
    year=2026,
    circular_reference="NSE/CMTR/71775",
    source_url="https://www.nseindia.com/resources/exchange-communication-holidays",
    verified_on=date(2026, 12, 9),
)

NSE_EQUITY_2026_HOLIDAYS: tuple[TradingHoliday, ...] = (
    TradingHoliday(holiday_date=date(2026, 1, 26), description="Republic Day"),
    TradingHoliday(holiday_date=date(2026, 3, 3), description="Holi"),
    TradingHoliday(holiday_date=date(2026, 3, 26), description="Shri Ram Navami"),
    TradingHoliday(holiday_date=date(2026, 3, 31), description="Shri Mahavir Jayanti"),
    TradingHoliday(holiday_date=date(2026, 4, 3), description="Good Friday"),
    TradingHoliday(holiday_date=date(2026, 4, 14), description="Dr. Baba Saheb Ambedkar Jayanti"),
    TradingHoliday(holiday_date=date(2026, 5, 1), description="Maharashtra Day"),
    TradingHoliday(holiday_date=date(2026, 5, 28), description="Bakri Id"),
    TradingHoliday(holiday_date=date(2026, 6, 26), description="Muharram"),
    TradingHoliday(holiday_date=date(2026, 9, 14), description="Ganesh Chaturthi"),
    TradingHoliday(holiday_date=date(2026, 10, 2), description="Mahatma Gandhi Jayanti"),
    TradingHoliday(holiday_date=date(2026, 10, 20), description="Dussehra"),
    TradingHoliday(holiday_date=date(2026, 11, 10), description="Diwali-Balipratipada"),
    TradingHoliday(
        holiday_date=date(2026, 11, 24),
        description="Prakash Gurpurb Sri Guru Nanak Dev",
    ),
    TradingHoliday(holiday_date=date(2026, 12, 25), description="Christmas"),
)

NSE_EQUITY_2026_SPECIAL_SESSIONS: tuple[SpecialTradingSession, ...] = (
    SpecialTradingSession(
        session_date=date(2026, 11, 8),
        name="Muhurat Trading (Diwali Laxmi Pujan)",
        notes="Special weekend evening trading session per NSE/CMTR/71775.",
    ),
)


class NSETradingCalendar:
    """Calendar-aware trading session service for NSE equities."""

    def __init__(
        self,
        *,
        metadata: TradingCalendarMetadata = NSE_EQUITY_2026_METADATA,
        holidays: tuple[TradingHoliday, ...] = NSE_EQUITY_2026_HOLIDAYS,
        special_sessions: tuple[SpecialTradingSession, ...] = NSE_EQUITY_2026_SPECIAL_SESSIONS,
    ) -> None:
        self.metadata = metadata
        self._holidays = {h.holiday_date: h for h in holidays}
        self._special_sessions = {s.session_date: s for s in special_sessions}
        self._supported_years = {metadata.year}

    def supports_date(self, target: date) -> bool:
        """Return True if the calendar includes official holiday data for target's year."""
        return target.year in self._supported_years

    @staticmethod
    def is_weekend(target: date) -> bool:
        """Return True for Saturday (5) and Sunday (6)."""
        return target.weekday() >= 5

    def get_holiday(self, target: date) -> TradingHoliday | None:
        """Return the official TradingHoliday if target is a scheduled weekday closure."""
        return self._holidays.get(target)

    def get_special_session(self, target: date) -> SpecialTradingSession | None:
        """Return SpecialTradingSession if target has a special session (e.g., Muhurat)."""
        return self._special_sessions.get(target)

    def is_trading_day(self, target: date) -> bool:
        """Return True if target is an expected NSE trading day."""
        if not self.supports_date(target):
            raise ValueError(
                f"Trading calendar only covers year(s) {sorted(self._supported_years)}, "
                f"got {target.year}."
            )
        if target in self._special_sessions:
            return True
        if self.is_weekend(target):
            return False
        return target not in self._holidays

    def expected_trading_days(self, start: date, end: date) -> list[date]:
        """List all expected trading days in [start, end] inclusive."""
        if end < start:
            return []
        days: list[date] = []
        cursor = start
        while cursor <= end:
            if self.is_trading_day(cursor):
                days.append(cursor)
            cursor += timedelta(days=1)
        return days

    def analyze_coverage(
        self,
        start: date,
        end: date,
        present_dates: set[date],
    ) -> CalendarCoverageReport:
        """Classify holidays, special sessions, and missing trading sessions in [start, end]."""
        if end < start:
            return CalendarCoverageReport(
                calendar_supported=True,
                coverage_from=start,
                coverage_to=end,
                expected_trading_days_count=0,
            )

        if not (self.supports_date(start) and self.supports_date(end)):
            return CalendarCoverageReport(
                calendar_supported=False,
                coverage_from=start,
                coverage_to=end,
                expected_trading_days_count=0,
            )

        expected = self.expected_trading_days(start, end)
        expected_regular = [d for d in expected if d not in self._special_sessions]
        expected_regular_set = set(expected_regular)

        observed_holidays: list[TradingHoliday] = []
        special_sessions: list[SpecialTradingSession] = []
        missing_special_sessions: list[SpecialTradingSession] = []
        bars_on_holidays: list[date] = []

        cursor = start
        while cursor <= end:
            holiday = self.get_holiday(cursor)
            if holiday is not None:
                if cursor in present_dates:
                    bars_on_holidays.append(cursor)
                else:
                    observed_holidays.append(holiday)

            special = self.get_special_session(cursor)
            if special is not None:
                special_sessions.append(special)
                if cursor not in present_dates:
                    missing_special_sessions.append(special)
            cursor += timedelta(days=1)

        # Only regular weekday trading sessions count as missing_trading_sessions;
        # unavailable special sessions (e.g., Sunday Muhurat Trading) are tracked separately.
        missing_trading = sorted(expected_regular_set - present_dates)

        return CalendarCoverageReport(
            calendar_supported=True,
            coverage_from=start,
            coverage_to=end,
            expected_trading_days_count=len(expected),
            observed_holidays_count=len(observed_holidays),
            observed_holidays=observed_holidays,
            special_sessions_count=len(special_sessions),
            special_sessions=special_sessions,
            missing_special_sessions=missing_special_sessions,
            missing_trading_sessions_count=len(missing_trading),
            missing_trading_sessions=missing_trading,
            bars_on_holidays=sorted(bars_on_holidays),
        )
