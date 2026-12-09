import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.integrations.common import ProviderClientError, ProviderRateLimitError
from app.integrations.market_data import NSEMarketDataMCPAdapter


def _test_settings() -> Settings:
    return Settings(
        nse_mcp_min_interval_seconds=0.0,
        provider_max_retries=1,
        provider_retry_base_delay_seconds=0.01,
        provider_timeout_seconds=5.0,
    )


class _MockToolResult:
    def __init__(self, payload: dict, *, is_error: bool = False) -> None:
        self.is_error = is_error
        self.content = [SimpleNamespace(text=json.dumps(payload))]


class _MockToolDef:
    def __init__(self, name: str, description: str, schema: dict) -> None:
        self._data = {
            "name": name,
            "description": description,
            "input_schema": schema,
        }

    def model_dump(self) -> dict:
        return self._data


class _FakeHTTPStatusError(Exception):
    def __init__(self, status_code: int, headers: dict[str, str] | None = None) -> None:
        self.response = SimpleNamespace(status_code=status_code, headers=headers or {})


def test_discover_tools_parses_both_servers() -> None:
    @asynccontextmanager
    async def fake_factory(url: str, timeout: float):
        class _Client:
            async def list_tools(self):
                if "bhavcopy" in url:
                    return SimpleNamespace(
                        tools=[
                            _MockToolDef(
                                "get_stock_history",
                                "Historical OHLCV",
                                {"type": "object", "required": ["symbol", "months", "endDate"]},
                            )
                        ]
                    )
                return SimpleNamespace(
                    tools=[
                        _MockToolDef(
                            "cm_get_stock_quote",
                            "Live quote",
                            {"type": "object", "required": ["symbol"]},
                        )
                    ]
                )

        yield _Client()

    adapter = NSEMarketDataMCPAdapter(_test_settings(), client_factory=fake_factory)
    servers = asyncio.run(adapter.discover_tools())
    assert [s.server_name for s in servers] == ["bhavcopy", "cmmkt"]
    assert servers[0].tools[0].name == "get_stock_history"
    assert servers[1].tools[0].name == "cm_get_stock_quote"
    assert servers[0].discovered_at_utc.tzinfo == UTC


def test_get_historical_ohlcv_for_two_nifty50_stocks() -> None:
    sample_histories = {
        "RELIANCE": {
            "symbol": "RELIANCE",
            "from_date": "2026-12-08",
            "to_date": "2026-12-09",
            "trading_days": 2,
            "source": "in-memory-cache",
            "summary": {
                "first_close": 1320.0,
                "last_close": 1324.9,
                "return_pct": 0.37,
                "period_low": 1298.1,
                "period_high": 1330.0,
                "avg_daily_vol": 20000000,
            },
            "data": [
                {
                    "symbol": "RELIANCE",
                    "series": "EQ",
                    "ltp": 1320.0,
                    "open": 1315.0,
                    "high": 1325.0,
                    "low": 1310.0,
                    "close": 1320.0,
                    "prevClose": 1318.0,
                    "volume": 18000000,
                    "totalTradedValue": 2.37e10,
                    "deliveryQty": 0,
                    "date": "2026-12-08",
                },
                {
                    "symbol": "RELIANCE",
                    "series": "EQ",
                    "ltp": 1324.9,
                    "open": 1322.1,
                    "high": 1326.4,
                    "low": 1298.1,
                    "close": 1324.9,
                    "prevClose": 1320.0,
                    "volume": 22520783,
                    "totalTradedValue": 2.95e10,
                    "deliveryQty": 0,
                    "date": "2026-12-09",
                },
            ],
        },
        "INFY": {
            "symbol": "INFY",
            "from_date": "2026-12-09",
            "to_date": "2026-12-09",
            "trading_days": 1,
            "source": "in-memory-cache",
            "data": [
                {
                    "symbol": "INFY",
                    "series": "EQ",
                    "open": 1238.0,
                    "high": 1258.6,
                    "low": 1226.3,
                    "close": 1252.8,
                    "prevClose": 1228.9,
                    "volume": 10600421,
                    "date": "2026-12-09",
                }
            ],
        },
    }

    @asynccontextmanager
    async def fake_factory(url: str, timeout: float):
        class _Client:
            async def call_tool(self, name: str, args: dict):
                assert name == "get_stock_history"
                return _MockToolResult(sample_histories[args["symbol"]])

        yield _Client()

    adapter = NSEMarketDataMCPAdapter(_test_settings(), client_factory=fake_factory)

    async def _run():
        rel = await adapter.get_historical_ohlcv("reliance", months=1)
        infy = await adapter.get_historical_ohlcv("INFY", months=1)
        return rel, infy

    rel, infy = asyncio.run(_run())
    assert rel.symbol == "RELIANCE"
    assert rel.trading_days == 2
    assert rel.unadjusted_prices is True
    assert rel.bars[-1].trading_date == date(2026, 12, 9)
    assert rel.bars[-1].close == 1324.9
    assert rel.retrieved_at_utc.tzinfo == UTC

    assert infy.symbol == "INFY"
    assert len(infy.bars) == 1
    assert infy.bars[0].close == 1252.8


def test_get_latest_quote_preserves_ist_and_utc_timestamps() -> None:
    @asynccontextmanager
    async def fake_factory(url: str, timeout: float):
        class _Client:
            async def call_tool(self, name: str, args: dict):
                assert name == "cm_get_stock_quote"
                return _MockToolResult(
                    {
                        "updatedAt": "2026-12-09T16:07:26.789556334Z",
                        "stock": {
                            "type": "CM",
                            "symbol": "RELIANCE",
                            "series": "EQ",
                            "openPrice": 1322.1,
                            "highPrice": 1326.4,
                            "lowPrice": 1298.1,
                            "preClosePrice": 1327.1,
                            "lastTradedPrice": 1324.9,
                            "change": -2.2,
                            "perChange": -0.17,
                            "volume": 22520783,
                            "value": 2954.5,
                            "fiftyTwoWeekHigh": 1611.8,
                            "fiftyTwoWeekLow": 1152.2,
                            "latestTimestamp": "2026-12-09 16:00:28",
                        },
                    }
                )

        yield _Client()

    adapter = NSEMarketDataMCPAdapter(_test_settings(), client_factory=fake_factory)
    quote = asyncio.run(adapter.get_latest_quote("RELIANCE"))
    assert quote.last_price == 1324.9
    assert quote.source_timestamp_raw == "2026-12-09 16:00:28"
    assert quote.source_timestamp_utc == datetime(2026, 12, 9, 10, 30, 28, tzinfo=UTC)
    assert quote.updated_at_utc is not None
    assert quote.updated_at_utc.tzinfo == UTC
    assert quote.retrieved_at_utc.tzinfo == UTC


def test_unknown_symbol_raises_client_error_without_retry() -> None:
    calls = 0

    @asynccontextmanager
    async def fake_factory(url: str, timeout: float):
        class _Client:
            async def call_tool(self, name: str, args: dict):
                nonlocal calls
                calls += 1
                return _MockToolResult({"error": "Symbol not found: BADSYM"})

        yield _Client()

    adapter = NSEMarketDataMCPAdapter(_test_settings(), client_factory=fake_factory)
    with pytest.raises(ProviderClientError, match="Symbol not found"):
        asyncio.run(adapter.get_historical_ohlcv("BADSYM"))
    assert calls == 1


def test_mcp_429_respects_retry_after_and_retries() -> None:
    calls = 0

    @asynccontextmanager
    async def fake_factory(url: str, timeout: float):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ExceptionGroup(
                "wrapped",
                [_FakeHTTPStatusError(429, headers={"Retry-After": "0.01"})],
            )

        class _Client:
            async def call_tool(self, name: str, args: dict):
                return _MockToolResult(
                    {
                        "updatedAt": "2026-12-09T16:07:26Z",
                        "stock": {
                            "symbol": "INFY",
                            "lastTradedPrice": 1252.8,
                            "latestTimestamp": "2026-12-09 16:00:28",
                        },
                    }
                )

        yield _Client()

    adapter = NSEMarketDataMCPAdapter(_test_settings(), client_factory=fake_factory)
    quote = asyncio.run(adapter.get_latest_quote("INFY"))
    assert calls == 2
    assert quote.symbol == "INFY"


def test_mcp_429_exhaustion_raises_rate_limit_error() -> None:
    @asynccontextmanager
    async def fake_factory(url: str, timeout: float):
        raise _FakeHTTPStatusError(429, headers={"Retry-After": "0.01"})
        yield  # pragma: no cover

    adapter = NSEMarketDataMCPAdapter(_test_settings(), client_factory=fake_factory)
    with pytest.raises(ProviderRateLimitError):
        asyncio.run(adapter.get_latest_quote("INFY"))


def test_get_corporate_actions_parses_events_and_warning() -> None:
    @asynccontextmanager
    async def fake_factory(url: str, timeout: float):
        class _Client:
            async def call_tool(self, name: str, args: dict):
                assert name == "get_corporate_actions"
                return _MockToolResult(
                    {
                        "symbol": "RELIANCE",
                        "from": "2024-01-01",
                        "to": "2026-12-09",
                        "count": 1,
                        "warning": "partial history",
                        "actions": [
                            {
                                "exDate": "2024-10-28",
                                "actionType": "BONUS",
                                "purpose": "Bonus 1:1",
                                "adjustmentFactor": 0.5,
                            }
                        ],
                    }
                )

        yield _Client()

    adapter = NSEMarketDataMCPAdapter(_test_settings(), client_factory=fake_factory)
    ca = asyncio.run(
        adapter.get_corporate_actions("RELIANCE", from_date="2024-01-01", to_date="2026-12-09")
    )
    assert ca.symbol == "RELIANCE"
    assert ca.count == 1
    assert ca.warning == "partial history"
    assert ca.actions[0].action_type == "BONUS"
    assert ca.actions[0].adjustment_factor == 0.5
    assert ca.retrieved_at_utc.tzinfo == UTC
