import asyncio
import json
import re
from datetime import UTC, date, datetime, timedelta

import httpx
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.integrations.common import (
    AsyncRateLimiter,
    ProviderClientError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTransportError,
    RetryPolicy,
    raise_for_provider_status,
    run_with_retries,
    utc_now,
)
from app.integrations.market_data.models import (
    CorporateActionEvent,
    CorporateActionSeries,
    HistoricalOHLCVSeries,
    HistoricalOHLCVSummary,
    MarketQuote,
    OHLCVBar,
)

_APIKEY_QUERY_RE = re.compile(r"(apikey=)[^&\s]+", re.IGNORECASE)


def _redact_api_key(text: str) -> str:
    return _APIKEY_QUERY_RE.sub(r"\1[REDACTED]", text)


class AlphaVantageWeeklyBar(BaseModel):
    """Normalized weekly OHLCV (and optional adjusted) bar from Alpha Vantage."""

    trading_date: date
    open: float
    high: float
    low: float
    close: float
    adjusted_close: float | None = None
    volume: int
    dividend_amount: float | None = None


class AlphaVantageWeeklySeries(BaseModel):
    """Normalized Alpha Vantage weekly or weekly-adjusted time series."""

    provider: str = "alpha_vantage"
    symbol: str
    adjusted: bool
    last_refreshed: date | None = None
    time_zone_raw: str | None = None
    bars: list[AlphaVantageWeeklyBar]
    retrieved_at_utc: datetime


class AlphaVantageSymbolMatch(BaseModel):
    """Normalized entry from Alpha Vantage SYMBOL_SEARCH."""

    symbol: str
    name: str
    asset_type: str
    region: str
    market_open: str | None = None
    market_close: str | None = None
    timezone: str | None = None
    currency: str | None = None
    match_score: float | None = None


class AlphaVantageEndpointProbe(BaseModel):
    """Availability classification for one Alpha Vantage endpoint."""

    function_name: str
    tier: str
    notes: str
    symbols_tested: list[str] = Field(default_factory=list)


class AlphaVantageAdapter:
    """Temporary provider feasibility adapter for Alpha Vantage (no key logged)."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        api_key_override: str | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._external_client = http_client is not None
        self._api_key_override = api_key_override
        self._client = http_client or httpx.AsyncClient(
            timeout=self._settings.provider_timeout_seconds,
            headers={"User-Agent": self._settings.provider_user_agent},
        )
        self._semaphore = asyncio.Semaphore(1)
        self._rate_limiter = AsyncRateLimiter(self._settings.alpha_vantage_min_interval_seconds)
        self._retry_policy = RetryPolicy(
            max_retries=self._settings.provider_max_retries,
            base_delay_seconds=self._settings.provider_retry_base_delay_seconds,
            rate_limit_fallback_seconds=max(
                12.5, self._settings.alpha_vantage_min_interval_seconds
            ),
        )

    async def __aenter__(self) -> "AlphaVantageAdapter":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close internally managed HTTP client, if any."""
        if not self._external_client:
            await self._client.aclose()

    def has_api_key(self) -> bool:
        """Return True if a non-empty API key is configured."""
        return bool(self._resolve_api_key(allow_demo=False))

    def _resolve_api_key(self, *, allow_demo: bool = False) -> str | None:
        if self._api_key_override and self._api_key_override.strip():
            return self._api_key_override.strip()
        secret = self._settings.alpha_vantage_api_key
        if secret is not None:
            val = secret.get_secret_value().strip()
            if val:
                return val
        return "demo" if allow_demo else None

    async def _query(
        self,
        params: dict[str, str],
        *,
        allow_demo: bool = False,
    ) -> tuple[dict[str, object], datetime]:
        api_key = self._resolve_api_key(allow_demo=allow_demo)
        if not api_key:
            raise ProviderClientError(
                "ALPHA_VANTAGE_API_KEY is not configured; cannot execute live Alpha Vantage call."
            )

        request_params = {**params, "apikey": api_key}

        async def _execute() -> httpx.Response:
            try:
                response = await self._client.get(
                    self._settings.alpha_vantage_base_url,
                    params=request_params,
                )
            except httpx.TimeoutException as exc:
                raise ProviderTransportError(
                    f"Alpha Vantage request timed out: {_redact_api_key(str(exc))}"
                ) from exc
            except httpx.TransportError as exc:
                raise ProviderTransportError(
                    f"Alpha Vantage transport error: {_redact_api_key(str(exc))}"
                ) from exc

            raise_for_provider_status(response, provider_name="Alpha Vantage")
            return response

        response = await run_with_retries(
            _execute,
            policy=self._retry_policy,
            semaphore=self._semaphore,
            rate_limiter=self._rate_limiter,
        )
        retrieved_at = utc_now()

        try:
            payload = response.json()
        except (ValueError, json.JSONDecodeError) as exc:
            raise ProviderResponseError("Alpha Vantage returned non-JSON response") from exc

        if not isinstance(payload, dict):
            raise ProviderResponseError("Alpha Vantage returned non-object JSON payload")

        self._check_provider_notice(payload)
        return payload, retrieved_at

    @staticmethod
    def _check_provider_notice(payload: dict[str, object]) -> None:
        if "Error Message" in payload and payload["Error Message"]:
            msg = _redact_api_key(str(payload["Error Message"]))
            raise ProviderClientError(f"Alpha Vantage error: {msg}")

        for notice_key in ("Note", "Information"):
            if notice_key in payload and payload[notice_key]:
                raw_msg = _redact_api_key(str(payload[notice_key]))
                lowered = raw_msg.lower()
                if "premium" in lowered and "demo" not in lowered:
                    raise ProviderClientError(
                        f"Alpha Vantage premium endpoint restriction: {raw_msg}"
                    )
                if any(
                    token in lowered
                    for token in (
                        "rate limit",
                        "requests per",
                        "25 requests",
                        "higher api call volume",
                        "thank you for using alpha vantage",
                    )
                ):
                    raise ProviderRateLimitError(f"Alpha Vantage rate limit: {raw_msg}")
                raise ProviderClientError(f"Alpha Vantage notice: {raw_msg}")

    async def get_weekly_ohlcv(
        self,
        symbol: str,
        *,
        adjusted: bool = False,
        allow_demo: bool = False,
    ) -> AlphaVantageWeeklySeries:
        """Fetch weekly (or weekly adjusted) OHLCV series for a symbol."""
        clean_symbol = symbol.strip().upper()
        if not clean_symbol:
            raise ProviderClientError("Symbol must not be empty")

        function_name = "TIME_SERIES_WEEKLY_ADJUSTED" if adjusted else "TIME_SERIES_WEEKLY"
        series_key = "Weekly Adjusted Time Series" if adjusted else "Weekly Time Series"
        payload, retrieved_at = await self._query(
            {"function": function_name, "symbol": clean_symbol},
            allow_demo=allow_demo,
        )

        meta = payload.get("Meta Data")
        raw_series = payload.get(series_key)
        if not isinstance(raw_series, dict):
            raise ProviderResponseError(f"Alpha Vantage missing '{series_key}' object")

        bars: list[AlphaVantageWeeklyBar] = []
        for date_str, values in raw_series.items():
            if not isinstance(values, dict):
                continue
            trading_d = date.fromisoformat(str(date_str))
            adj_close = (
                float(values["5. adjusted close"])
                if adjusted and values.get("5. adjusted close") is not None
                else None
            )
            vol_key = "6. volume" if adjusted else "5. volume"
            div_amount = (
                float(values["7. dividend amount"])
                if adjusted and values.get("7. dividend amount") is not None
                else None
            )
            bars.append(
                AlphaVantageWeeklyBar(
                    trading_date=trading_d,
                    open=float(values["1. open"]),
                    high=float(values["2. high"]),
                    low=float(values["3. low"]),
                    close=float(values["4. close"]),
                    adjusted_close=adj_close,
                    volume=int(float(values[vol_key])),
                    dividend_amount=div_amount,
                )
            )
        bars.sort(key=lambda b: b.trading_date)

        last_refreshed = None
        tz_raw = None
        if isinstance(meta, dict):
            raw_lr = meta.get("3. Last Refreshed")
            if isinstance(raw_lr, str) and raw_lr.strip():
                last_refreshed = date.fromisoformat(raw_lr.strip()[:10])
            raw_tz = meta.get("4. Time Zone")
            if isinstance(raw_tz, str):
                tz_raw = raw_tz.strip()

        return AlphaVantageWeeklySeries(
            symbol=clean_symbol,
            adjusted=adjusted,
            last_refreshed=last_refreshed,
            time_zone_raw=tz_raw,
            bars=bars,
            retrieved_at_utc=retrieved_at,
        )

    async def get_daily_ohlcv(
        self,
        symbol: str,
        *,
        outputsize: str = "compact",
        allow_demo: bool = False,
    ) -> HistoricalOHLCVSeries:
        """Fetch raw daily OHLCV bars via `TIME_SERIES_DAILY` (free tier, unadjusted)."""
        clean_symbol = symbol.strip().upper()
        if not clean_symbol:
            raise ProviderClientError("Symbol must not be empty")

        payload, retrieved_at = await self._query(
            {
                "function": "TIME_SERIES_DAILY",
                "symbol": clean_symbol,
                "outputsize": outputsize,
            },
            allow_demo=allow_demo,
        )
        raw_series = payload.get("Time Series (Daily)")
        if not isinstance(raw_series, dict):
            raise ProviderResponseError("Alpha Vantage missing 'Time Series (Daily)' object")

        bars: list[OHLCVBar] = []
        for date_str, values in raw_series.items():
            if not isinstance(values, dict):
                continue
            bars.append(
                OHLCVBar(
                    symbol=clean_symbol,
                    trading_date=date.fromisoformat(str(date_str)),
                    open=float(values["1. open"]),
                    high=float(values["2. high"]),
                    low=float(values["3. low"]),
                    close=float(values["4. close"]),
                    volume=int(float(values["5. volume"])),
                )
            )
        bars.sort(key=lambda b: b.trading_date)
        if not bars:
            raise ProviderResponseError("Alpha Vantage returned empty daily time series")

        return HistoricalOHLCVSeries(
            provider="alpha_vantage_daily",
            symbol=clean_symbol,
            from_date=bars[0].trading_date,
            to_date=bars[-1].trading_date,
            trading_days=len(bars),
            unadjusted_prices=True,
            bars=bars,
            retrieved_at_utc=retrieved_at,
        )

    async def get_historical_ohlcv(
        self,
        symbol: str,
        *,
        months: int = 1,
        end_date: str = "today",
    ) -> HistoricalOHLCVSeries:
        """Implement MarketDataProvider using weekly OHLCV filtered to requested months."""
        weekly = await self.get_weekly_ohlcv(symbol, adjusted=False)
        cutoff_end = utc_now().date() if end_date in ("today", "") else date.fromisoformat(end_date)
        cutoff_start = cutoff_end - timedelta(days=max(1, months) * 31)
        filtered = [b for b in weekly.bars if cutoff_start <= b.trading_date <= cutoff_end]
        bars = [
            OHLCVBar(
                symbol=weekly.symbol,
                trading_date=b.trading_date,
                open=b.open,
                high=b.high,
                low=b.low,
                close=b.close,
                volume=b.volume,
            )
            for b in filtered
        ]
        if not bars:
            raise ProviderResponseError(
                f"Alpha Vantage returned no weekly bars for {weekly.symbol}"
            )

        summary = HistoricalOHLCVSummary(
            first_close=bars[0].close,
            last_close=bars[-1].close,
            period_low=min(b.low for b in bars),
            period_high=max(b.high for b in bars),
        )
        return HistoricalOHLCVSeries(
            provider="alpha_vantage_weekly",
            symbol=weekly.symbol,
            from_date=bars[0].trading_date,
            to_date=bars[-1].trading_date,
            trading_days=len(bars),
            unadjusted_prices=True,
            bars=bars,
            summary=summary,
            retrieved_at_utc=weekly.retrieved_at_utc,
        )

    async def get_latest_quote(
        self,
        symbol: str,
        *,
        allow_demo: bool = False,
    ) -> MarketQuote:
        """Implement MarketDataProvider using Alpha Vantage `GLOBAL_QUOTE`."""
        clean_symbol = symbol.strip().upper()
        if not clean_symbol:
            raise ProviderClientError("Symbol must not be empty")

        payload, retrieved_at = await self._query(
            {"function": "GLOBAL_QUOTE", "symbol": clean_symbol},
            allow_demo=allow_demo,
        )
        quote = payload.get("Global Quote")
        if not isinstance(quote, dict) or not quote:
            raise ProviderResponseError(
                f"Alpha Vantage returned empty Global Quote for {clean_symbol}"
            )

        raw_price = quote.get("05. price")
        if raw_price is None:
            raise ProviderResponseError("Alpha Vantage Global Quote missing '05. price'")

        raw_day = quote.get("07. latest trading day")
        source_ts_utc = None
        source_ts_raw = None
        if isinstance(raw_day, str) and raw_day.strip():
            source_ts_raw = raw_day.strip()
            parsed_d = date.fromisoformat(source_ts_raw)
            source_ts_utc = datetime(parsed_d.year, parsed_d.month, parsed_d.day, tzinfo=UTC)

        raw_pct = quote.get("10. change percent")
        pct_val = None
        if isinstance(raw_pct, str) and raw_pct.strip():
            pct_val = float(raw_pct.strip().rstrip("%"))

        return MarketQuote(
            provider="alpha_vantage",
            symbol=str(quote.get("01. symbol") or clean_symbol),
            last_price=float(raw_price),
            open=float(quote["02. open"]) if quote.get("02. open") is not None else None,
            high=float(quote["03. high"]) if quote.get("03. high") is not None else None,
            low=float(quote["04. low"]) if quote.get("04. low") is not None else None,
            prev_close=(
                float(quote["08. previous close"])
                if quote.get("08. previous close") is not None
                else None
            ),
            change=float(quote["09. change"]) if quote.get("09. change") is not None else None,
            pct_change=pct_val,
            volume=int(float(quote["06. volume"])) if quote.get("06. volume") is not None else None,
            source_timestamp_utc=source_ts_utc,
            source_timestamp_raw=source_ts_raw,
            retrieved_at_utc=retrieved_at,
        )

    async def get_corporate_actions(
        self,
        symbol: str,
        *,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> CorporateActionSeries:
        """Extract weekly dividend events via `TIME_SERIES_WEEKLY_ADJUSTED`."""
        weekly_adj = await self.get_weekly_ohlcv(symbol, adjusted=True)
        start_d = date.fromisoformat(from_date) if from_date else date.min
        end_d = date.fromisoformat(to_date) if to_date else date.max
        actions = [
            CorporateActionEvent(
                ex_date=b.trading_date,
                action_type="DIVIDEND",
                purpose=f"Weekly dividend {b.dividend_amount}",
                adjustment_factor=1.0,
            )
            for b in weekly_adj.bars
            if b.dividend_amount and b.dividend_amount > 0 and start_d <= b.trading_date <= end_d
        ]
        eff_from = weekly_adj.bars[0].trading_date if weekly_adj.bars else start_d
        eff_to = weekly_adj.bars[-1].trading_date if weekly_adj.bars else end_d
        return CorporateActionSeries(
            provider="alpha_vantage",
            symbol=weekly_adj.symbol,
            from_date=eff_from,
            to_date=eff_to,
            count=len(actions),
            actions=actions,
            warning=(
                "Alpha Vantage weekly adjusted dividend events only; "
                "split events require premium endpoints."
            ),
            retrieved_at_utc=weekly_adj.retrieved_at_utc,
        )

    async def search_symbols(
        self,
        keywords: str,
        *,
        allow_demo: bool = False,
    ) -> list[AlphaVantageSymbolMatch]:
        """Search Alpha Vantage symbols via `SYMBOL_SEARCH`."""
        clean_kw = keywords.strip()
        if not clean_kw:
            raise ProviderClientError("Search keywords must not be empty")

        payload, _ = await self._query(
            {"function": "SYMBOL_SEARCH", "keywords": clean_kw},
            allow_demo=allow_demo,
        )
        matches = payload.get("bestMatches")
        if not isinstance(matches, list):
            raise ProviderResponseError("Alpha Vantage SYMBOL_SEARCH missing 'bestMatches' list")

        parsed: list[AlphaVantageSymbolMatch] = []
        for item in matches:
            if not isinstance(item, dict):
                continue
            parsed.append(
                AlphaVantageSymbolMatch(
                    symbol=str(item["1. symbol"]),
                    name=str(item.get("2. name") or ""),
                    asset_type=str(item.get("3. type") or ""),
                    region=str(item.get("4. region") or ""),
                    market_open=item.get("5. marketOpen"),
                    market_close=item.get("6. marketClose"),
                    timezone=item.get("7. timezone"),
                    currency=item.get("8. currency"),
                    match_score=(
                        float(item["9. matchScore"])
                        if item.get("9. matchScore") is not None
                        else None
                    ),
                )
            )
        return parsed
