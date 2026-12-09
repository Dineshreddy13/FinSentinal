import asyncio
import json
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date
from typing import Any, Literal

import mcp
from mcp import MCPError

from app.core.config import Settings, get_settings
from app.integrations.common import (
    AsyncRateLimiter,
    ProviderClientError,
    ProviderError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTransportError,
    RetryPolicy,
    parse_iso_utc,
    parse_ist_timestamp_to_utc,
    parse_retry_after,
    run_with_retries,
    utc_now,
)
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

MCPClientFactory = Callable[[str, float], AbstractAsyncContextManager[Any]]


def default_mcp_client_factory(url: str, read_timeout_seconds: float) -> mcp.Client:
    """Create an official MCP Streamable HTTP client."""
    return mcp.Client(url, read_timeout_seconds=read_timeout_seconds)


def _iter_leaf_exceptions(exc: BaseException) -> list[BaseException]:
    if isinstance(exc, BaseExceptionGroup):
        leaves: list[BaseException] = []
        for child in exc.exceptions:
            leaves.extend(_iter_leaf_exceptions(child))
        return leaves
    return [exc]


def _classify_mcp_exception(exc: BaseException) -> ProviderError:
    if isinstance(exc, ProviderError):
        return exc

    for leaf in _iter_leaf_exceptions(exc):
        if isinstance(leaf, ProviderError):
            return leaf
        if isinstance(leaf, TimeoutError):
            return ProviderTransportError(f"MCP request timed out: {leaf}")

        response = getattr(leaf, "response", None)
        status_code = getattr(response, "status_code", None)
        if isinstance(status_code, int):
            if status_code == 429:
                headers = getattr(response, "headers", {})
                raw_retry_after = None
                if hasattr(headers, "get"):
                    raw_retry_after = headers.get("retry-after") or headers.get("Retry-After")
                retry_after = parse_retry_after(raw_retry_after)
                return ProviderRateLimitError(
                    "NSE MCP server returned HTTP 429",
                    retry_after_seconds=retry_after,
                )
            if status_code == 408:
                return ProviderTransportError("NSE MCP server returned HTTP 408")
            if 400 <= status_code < 500:
                return ProviderClientError(f"NSE MCP rejected request with HTTP {status_code}")
            if status_code >= 500:
                return ProviderTransportError(f"NSE MCP server error HTTP {status_code}")

        if isinstance(leaf, MCPError):
            code = getattr(getattr(leaf, "error", None), "code", None)
            if code in (-32600, -32601, -32602):
                return ProviderClientError(f"MCP protocol client error ({code}): {leaf}")
            return ProviderTransportError(f"MCP error: {leaf}")

        if isinstance(leaf, OSError):
            return ProviderTransportError(f"MCP network error: {leaf}")

    return ProviderTransportError(f"MCP call failed: {exc}")


def _extract_json_payload(result: Any) -> dict[str, Any]:
    is_error = bool(getattr(result, "is_error", False) or getattr(result, "isError", False))
    texts: list[str] = []
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)
        if isinstance(text, str) and text.strip():
            texts.append(text)

    if not texts:
        raise ProviderResponseError("NSE MCP tool returned an empty response payload")

    raw_text = "\n".join(texts)
    if is_error:
        raise ProviderClientError(f"NSE MCP tool error: {raw_text}")

    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ProviderResponseError(f"NSE MCP returned non-JSON payload: {exc}") from exc

    if not isinstance(payload, dict):
        raise ProviderResponseError("NSE MCP returned non-object JSON payload")

    if "error" in payload and payload["error"]:
        raise ProviderClientError(f"NSE MCP error: {payload['error']}")

    return payload


class NSEMarketDataMCPAdapter:
    """Async adapter for NSE India Bhavcopy and CM Market MCP servers."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        client_factory: MCPClientFactory = default_mcp_client_factory,
    ) -> None:
        self._settings = settings or get_settings()
        self._client_factory = client_factory
        self._semaphore = asyncio.Semaphore(self._settings.provider_max_concurrency)
        self._rate_limiter = AsyncRateLimiter(self._settings.nse_mcp_min_interval_seconds)
        self._retry_policy = RetryPolicy(
            max_retries=self._settings.provider_max_retries,
            base_delay_seconds=self._settings.provider_retry_base_delay_seconds,
        )

    def _endpoints(self) -> dict[str, str]:
        return {
            "bhavcopy": self._settings.nse_mcp_bhavcopy_url,
            "cmmkt": self._settings.nse_mcp_cmmkt_url,
        }

    async def _with_client(
        self,
        url: str,
        fn: Callable[[Any], Any],
    ) -> Any:
        async def _execute() -> Any:
            try:
                async with asyncio.timeout(self._settings.provider_timeout_seconds):
                    async with self._client_factory(
                        url, self._settings.provider_mcp_read_timeout_seconds
                    ) as client:
                        return await fn(client)
            except BaseException as exc:
                raise _classify_mcp_exception(exc) from exc

        return await run_with_retries(
            _execute,
            policy=self._retry_policy,
            semaphore=self._semaphore,
            rate_limiter=self._rate_limiter,
        )

    async def discover_tools(
        self,
        server: Literal["bhavcopy", "cmmkt"] | None = None,
    ) -> list[MCPServerTools]:
        """Connect to NSE MCP servers and discover available tools and schemas."""
        endpoints = self._endpoints()
        targets = {server: endpoints[server]} if server is not None else endpoints

        discoveries: list[MCPServerTools] = []
        for server_name, url in targets.items():
            raw_tools = await self._with_client(url, lambda c: c.list_tools())
            discovered_at = utc_now()
            parsed_tools: list[MCPToolInfo] = []
            for tool in getattr(raw_tools, "tools", []) or []:
                dumped = tool.model_dump() if hasattr(tool, "model_dump") else dict(tool)
                schema = dumped.get("input_schema") or dumped.get("inputSchema") or {}
                parsed_tools.append(
                    MCPToolInfo(
                        name=dumped["name"],
                        description=dumped.get("description") or "",
                        input_schema=schema,
                    )
                )
            discoveries.append(
                MCPServerTools(
                    server_name=server_name,
                    endpoint_url=url,
                    tools=parsed_tools,
                    discovered_at_utc=discovered_at,
                )
            )
        return discoveries

    async def get_historical_ohlcv(
        self,
        symbol: str,
        *,
        months: int = 1,
        end_date: str = "today",
    ) -> HistoricalOHLCVSeries:
        """Fetch historical daily OHLCV bars via Bhavcopy `get_stock_history`."""
        clean_symbol = symbol.strip().upper()
        if not clean_symbol:
            raise ProviderClientError("Symbol must not be empty")
        if months < 0 or months > 3:
            raise ProviderClientError("Bhavcopy get_stock_history supports months between 0 and 3")

        arguments = {
            "symbol": clean_symbol,
            "months": months,
            "endDate": end_date,
        }
        result = await self._with_client(
            self._settings.nse_mcp_bhavcopy_url,
            lambda c: c.call_tool("get_stock_history", arguments),
        )
        retrieved_at = utc_now()
        payload = _extract_json_payload(result)

        raw_rows = payload.get("data")
        if not isinstance(raw_rows, list):
            raise ProviderResponseError("Bhavcopy get_stock_history missing 'data' array")

        bars = [
            OHLCVBar(
                symbol=str(row.get("symbol") or clean_symbol),
                series=row.get("series"),
                trading_date=date.fromisoformat(row["date"]),
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                prev_close=float(row["prevClose"]) if row.get("prevClose") is not None else None,
                ltp=float(row["ltp"]) if row.get("ltp") is not None else None,
                volume=int(row["volume"]),
                total_traded_value=(
                    float(row["totalTradedValue"])
                    if row.get("totalTradedValue") is not None
                    else None
                ),
                delivery_qty=(
                    int(row["deliveryQty"]) if row.get("deliveryQty") is not None else None
                ),
            )
            for row in raw_rows
        ]

        raw_summary = payload.get("summary")
        summary = (
            HistoricalOHLCVSummary.model_validate(raw_summary)
            if isinstance(raw_summary, dict)
            else None
        )

        return HistoricalOHLCVSeries(
            symbol=str(payload.get("symbol") or clean_symbol),
            from_date=date.fromisoformat(payload["from_date"]),
            to_date=date.fromisoformat(payload["to_date"]),
            trading_days=int(payload.get("trading_days", len(bars))),
            unadjusted_prices=True,
            bars=bars,
            summary=summary,
            next_end_date=payload.get("next_end_date"),
            source_name=payload.get("source"),
            retrieved_at_utc=retrieved_at,
        )

    async def get_latest_quote(self, symbol: str) -> MarketQuote:
        """Fetch latest quote via CM Market `cm_get_stock_quote`."""
        clean_symbol = symbol.strip().upper()
        if not clean_symbol:
            raise ProviderClientError("Symbol must not be empty")

        result = await self._with_client(
            self._settings.nse_mcp_cmmkt_url,
            lambda c: c.call_tool("cm_get_stock_quote", {"symbol": clean_symbol}),
        )
        retrieved_at = utc_now()
        payload = _extract_json_payload(result)

        stock = payload.get("stock")
        if not isinstance(stock, dict):
            raise ProviderResponseError("CM Market cm_get_stock_quote missing 'stock' object")

        raw_updated_at = payload.get("updatedAt")
        updated_at_utc = parse_iso_utc(raw_updated_at) if isinstance(raw_updated_at, str) else None

        raw_latest_ts = stock.get("latestTimestamp")
        source_ts_utc = (
            parse_ist_timestamp_to_utc(raw_latest_ts)
            if isinstance(raw_latest_ts, str) and raw_latest_ts.strip()
            else updated_at_utc
        )

        raw_ltp = stock.get("lastTradedPrice")
        if raw_ltp is None:
            raise ProviderResponseError("CM Market cm_get_stock_quote missing 'lastTradedPrice'")

        return MarketQuote(
            symbol=str(stock.get("symbol") or clean_symbol),
            series=stock.get("series"),
            last_price=float(raw_ltp),
            open=float(stock["openPrice"]) if stock.get("openPrice") is not None else None,
            high=float(stock["highPrice"]) if stock.get("highPrice") is not None else None,
            low=float(stock["lowPrice"]) if stock.get("lowPrice") is not None else None,
            prev_close=(
                float(stock["preClosePrice"]) if stock.get("preClosePrice") is not None else None
            ),
            change=float(stock["change"]) if stock.get("change") is not None else None,
            pct_change=float(stock["perChange"]) if stock.get("perChange") is not None else None,
            volume=int(stock["volume"]) if stock.get("volume") is not None else None,
            value=float(stock["value"]) if stock.get("value") is not None else None,
            fifty_two_week_high=(
                float(stock["fiftyTwoWeekHigh"])
                if stock.get("fiftyTwoWeekHigh") is not None
                else None
            ),
            fifty_two_week_low=(
                float(stock["fiftyTwoWeekLow"])
                if stock.get("fiftyTwoWeekLow") is not None
                else None
            ),
            source_timestamp_utc=source_ts_utc,
            source_timestamp_raw=raw_latest_ts if isinstance(raw_latest_ts, str) else None,
            updated_at_utc=updated_at_utc,
            retrieved_at_utc=retrieved_at,
        )

    async def get_corporate_actions(
        self,
        symbol: str,
        *,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> CorporateActionSeries:
        """Fetch corporate-action events via Bhavcopy `get_corporate_actions`."""
        clean_symbol = symbol.strip().upper()
        if not clean_symbol:
            raise ProviderClientError("Symbol must not be empty")

        arguments = {
            "symbol": clean_symbol,
            "fromDate": from_date or "",
            "toDate": to_date or "",
        }
        result = await self._with_client(
            self._settings.nse_mcp_bhavcopy_url,
            lambda c: c.call_tool("get_corporate_actions", arguments),
        )
        retrieved_at = utc_now()
        payload = _extract_json_payload(result)

        raw_actions = payload.get("actions")
        if not isinstance(raw_actions, list):
            raise ProviderResponseError("Bhavcopy get_corporate_actions missing 'actions' array")

        actions = [
            CorporateActionEvent(
                ex_date=date.fromisoformat(row["exDate"]),
                action_type=str(row.get("actionType") or "OTHER"),
                purpose=str(row.get("purpose") or "").strip(),
                adjustment_factor=float(row.get("adjustmentFactor", 1.0)),
            )
            for row in raw_actions
        ]

        return CorporateActionSeries(
            symbol=str(payload.get("symbol") or clean_symbol),
            from_date=date.fromisoformat(payload["from"]),
            to_date=date.fromisoformat(payload["to"]),
            count=int(payload.get("count", len(actions))),
            actions=actions,
            warning=payload.get("warning"),
            retrieved_at_utc=retrieved_at,
        )
