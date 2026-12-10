from collections.abc import Sequence
from datetime import date
from typing import TYPE_CHECKING, Protocol

from app.integrations.market_data.models import (
    CorporateActionSeries,
    HistoricalOHLCVSeries,
    MarketQuote,
)

if TYPE_CHECKING:
    from app.services.risk_contracts import AuthorizedPriceSeries, DataFrequency


class MarketDataProvider(Protocol):
    """Replaceable interface for raw market-data adapters."""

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


class AuthorizedHistoricalPriceProvider(Protocol):
    """Provider-independent interface supplying authorized adjusted price series.

    Implementations may adapt licensed exchange feeds, user-provided research files,
    or explicitly authorized API adapters without altering core risk calculations or
    assuming unverified retention rights.
    """

    @property
    def provider_name(self) -> str: ...

    async def get_adjusted_price_series(
        self,
        canonical_keys: Sequence[str],
        *,
        exchange: str,
        frequency: "DataFrequency",
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list["AuthorizedPriceSeries"]:
        """Fetch aligned/authorized historical adjusted-close series for risk analysis."""
        ...
