from typing import Protocol

from app.integrations.market_data.models import (
    CorporateActionSeries,
    HistoricalOHLCVSeries,
    MarketQuote,
)


class MarketDataProvider(Protocol):
    """Replaceable interface for market-data adapters."""

    async def get_historical_ohlcv(
        self,
        symbol: str,
        *,
        months: int = 1,
        end_date: str = "today",
    ) -> HistoricalOHLCVSeries:
        """Fetch historical daily OHLCV bars for an equity symbol."""
        ...

    async def get_latest_quote(self, symbol: str) -> MarketQuote:
        """Fetch the latest available market quote for an equity symbol."""
        ...

    async def get_corporate_actions(
        self,
        symbol: str,
        *,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> CorporateActionSeries:
        """Fetch corporate-action events for an equity symbol."""
        ...
