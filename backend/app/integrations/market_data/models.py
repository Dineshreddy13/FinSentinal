from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field


class MCPToolInfo(BaseModel):
    """Discovered MCP tool metadata."""

    name: str
    description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)


class MCPServerTools(BaseModel):
    """Tool discovery summary for one MCP server endpoint."""

    server_name: str
    endpoint_url: str
    tools: list[MCPToolInfo]
    discovered_at_utc: datetime


class OHLCVBar(BaseModel):
    """Normalized daily OHLCV bar."""

    symbol: str
    series: str | None = None
    trading_date: date
    open: float
    high: float
    low: float
    close: float
    prev_close: float | None = None
    ltp: float | None = None
    volume: int
    total_traded_value: float | None = None
    delivery_qty: int | None = None


class HistoricalOHLCVSummary(BaseModel):
    """Summary statistics reported by Bhavcopy MCP."""

    first_close: float | None = None
    last_close: float | None = None
    return_pct: float | None = None
    period_low: float | None = None
    period_high: float | None = None
    avg_daily_vol: float | None = None


class HistoricalOHLCVSeries(BaseModel):
    """Normalized historical OHLCV response."""

    provider: str = "nse_mcp_bhavcopy"
    symbol: str
    from_date: date
    to_date: date
    trading_days: int
    unadjusted_prices: bool = True
    bars: list[OHLCVBar]
    summary: HistoricalOHLCVSummary | None = None
    next_end_date: str | None = None
    source_name: str | None = None
    retrieved_at_utc: datetime


class MarketQuote(BaseModel):
    """Normalized latest quote response with source and retrieval timestamps."""

    provider: str = "nse_mcp_cmmkt"
    symbol: str
    series: str | None = None
    last_price: float
    open: float | None = None
    high: float | None = None
    low: float | None = None
    prev_close: float | None = None
    change: float | None = None
    pct_change: float | None = None
    volume: int | None = None
    value: float | None = None
    fifty_two_week_high: float | None = None
    fifty_two_week_low: float | None = None
    source_timestamp_utc: datetime | None = None
    source_timestamp_raw: str | None = None
    updated_at_utc: datetime | None = None
    retrieved_at_utc: datetime


class CorporateActionEvent(BaseModel):
    """Normalized corporate action event from NSE."""

    ex_date: date
    action_type: str
    purpose: str
    adjustment_factor: float = 1.0


class CorporateActionSeries(BaseModel):
    """Normalized corporate-actions response from Bhavcopy MCP."""

    provider: str = "nse_mcp_bhavcopy"
    symbol: str
    from_date: date
    to_date: date
    count: int
    actions: list[CorporateActionEvent]
    warning: str | None = None
    retrieved_at_utc: datetime
