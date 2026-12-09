"""Market-data provider interfaces, models, and adapters."""

from app.integrations.market_data.alpha_vantage import (
    AlphaVantageAdapter,
    AlphaVantageEndpointProbe,
    AlphaVantageSymbolMatch,
    AlphaVantageWeeklyBar,
    AlphaVantageWeeklySeries,
)
from app.integrations.market_data.base import MarketDataProvider
from app.integrations.market_data.models import (
    CorporateActionEvent,
    CorporateActionSeries,
    HistoricalOHLCVSeries,
    HistoricalOHLCVSummary,
    MarketQuote,
    MCPServerTools,
    MCPToolInfo,
    OHLCVBar,
)
from app.integrations.market_data.nse_mcp import NSEMarketDataMCPAdapter

__all__ = [
    "AlphaVantageAdapter",
    "AlphaVantageEndpointProbe",
    "AlphaVantageSymbolMatch",
    "AlphaVantageWeeklyBar",
    "AlphaVantageWeeklySeries",
    "CorporateActionEvent",
    "CorporateActionSeries",
    "HistoricalOHLCVSeries",
    "HistoricalOHLCVSummary",
    "MCPServerTools",
    "MCPToolInfo",
    "MarketDataProvider",
    "MarketQuote",
    "NSEMarketDataMCPAdapter",
    "OHLCVBar",
]
