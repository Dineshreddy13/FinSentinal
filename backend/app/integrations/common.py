import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import httpx

IST = ZoneInfo("Asia/Kolkata")


class ProviderError(Exception):
    """Base error for all external data-provider failures."""


class ProviderClientError(ProviderError):
    """Permanent client or domain error (4xx, unknown symbol); must not be retried."""


class ProviderRateLimitError(ProviderError):
    """Transient HTTP 429 or upstream rate limit with optional Retry-After delay."""

    def __init__(self, message: str, *, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class ProviderTransportError(ProviderError):
    """Transient network, timeout, or upstream 5xx transport error."""


class ProviderResponseError(ProviderError):
    """Provider returned malformed or unexpected payload structure."""


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def parse_iso_utc(raw: str) -> datetime:
    """Parse an ISO-8601 timestamp string into timezone-aware UTC."""
    normalized = raw.strip()
    if normalized.endswith("Z"):
        normalized = f"{normalized[:-1]}+00:00"
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def parse_ist_timestamp_to_utc(raw: str) -> datetime:
    """Parse an NSE IST timestamp (`YYYY-MM-DD HH:MM:SS` or ISO) into UTC."""
    normalized = raw.strip()
    if normalized.endswith("Z") or "+" in normalized[10:]:
        return parse_iso_utc(normalized)
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    return parsed.astimezone(UTC)


def parse_gdelt_seendate_to_utc(raw: str) -> datetime:
    """Parse GDELT `seendate` (`YYYYMMDDTHHMMSSZ`) into timezone-aware UTC."""
    normalized = raw.strip()
    for fmt in ("%Y%m%dT%H%M%SZ", "%Y%m%d%H%M%S"):
        try:
            return datetime.strptime(normalized, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return parse_iso_utc(normalized)


def parse_retry_after(value: str | None, *, now: datetime | None = None) -> float | None:
    """Parse an HTTP Retry-After header (seconds or HTTP-date) into delay seconds."""
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    try:
        return max(0.0, float(stripped))
    except ValueError:
        pass
    try:
        target = parsedate_to_datetime(stripped)
        if target.tzinfo is None:
            target = target.replace(tzinfo=UTC)
        reference = now if now is not None else utc_now()
        return max(0.0, (target.astimezone(UTC) - reference).total_seconds())
    except (TypeError, ValueError):
        return None


class AsyncRateLimiter:
    """Conservative async rate limiter enforcing minimum spacing between calls."""

    def __init__(
        self,
        min_interval_seconds: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._min_interval = max(0.0, min_interval_seconds)
        self._clock = clock
        self._sleeper = sleeper
        self._lock = asyncio.Lock()
        self._next_allowed: float = 0.0

    async def acquire(self) -> None:
        """Wait until the minimum interval since the previous request has elapsed."""
        if self._min_interval <= 0:
            return
        async with self._lock:
            now = self._clock()
            if now < self._next_allowed:
                await self._sleeper(self._next_allowed - now)
                now = self._clock()
            self._next_allowed = now + self._min_interval


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Controlled retry configuration for transient provider failures."""

    max_retries: int = 3
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 30.0
    rate_limit_fallback_seconds: float = 5.5


async def run_with_retries[T](
    operation: Callable[[], Awaitable[T]],
    *,
    policy: RetryPolicy,
    semaphore: asyncio.Semaphore | None = None,
    rate_limiter: AsyncRateLimiter | None = None,
    sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> T:
    """Execute an async provider call with throttling, bounded concurrency, and retries.

    Permanent `ProviderClientError` and `ProviderResponseError` failures are raised
    immediately without retry. `ProviderRateLimitError` honors `Retry-After` when
    provided, or falls back to `policy.rate_limit_fallback_seconds`.
    """
    attempt = 0
    while True:
        try:
            if rate_limiter is not None:
                await rate_limiter.acquire()
            if semaphore is not None:
                async with semaphore:
                    return await operation()
            return await operation()
        except (ProviderClientError, ProviderResponseError):
            raise
        except ProviderRateLimitError as exc:
            if attempt >= policy.max_retries:
                raise
            delay = (
                exc.retry_after_seconds
                if exc.retry_after_seconds is not None
                else max(
                    policy.rate_limit_fallback_seconds,
                    policy.base_delay_seconds * (2**attempt),
                )
            )
            delay = min(max(0.0, delay), policy.max_delay_seconds)
            attempt += 1
            await sleeper(delay)
        except ProviderTransportError:
            if attempt >= policy.max_retries:
                raise
            delay = min(policy.base_delay_seconds * (2**attempt), policy.max_delay_seconds)
            attempt += 1
            await sleeper(delay)


def raise_for_provider_status(response: httpx.Response, *, provider_name: str) -> None:
    """Map HTTP status codes to typed provider errors without retrying 4xx client errors."""
    status_code = response.status_code
    if 200 <= status_code < 300:
        return
    if status_code == 429:
        retry_after = parse_retry_after(response.headers.get("retry-after"))
        detail = response.text.strip()[:300]
        raise ProviderRateLimitError(
            f"{provider_name} rate limit (HTTP 429): {detail}",
            retry_after_seconds=retry_after,
        )
    if status_code == 408:
        raise ProviderTransportError(f"{provider_name} request timeout (HTTP 408)")
    if 400 <= status_code < 500:
        raise ProviderClientError(
            f"{provider_name} rejected request with HTTP {status_code}: "
            f"{response.text.strip()[:300]}"
        )
    raise ProviderTransportError(f"{provider_name} server error HTTP {status_code}")


async def download_bounded_bytes(
    client: httpx.AsyncClient,
    url: str,
    *,
    max_bytes: int,
    provider_name: str,
) -> bytes:
    """Stream an HTTP GET response while enforcing an upper byte limit."""
    try:
        async with client.stream("GET", url) as response:
            status_code = response.status_code
            if status_code < 200 or status_code >= 300:
                await response.aread()
                raise_for_provider_status(response, provider_name=provider_name)

            raw_length = response.headers.get("content-length")
            if raw_length is not None:
                try:
                    declared = int(raw_length)
                except ValueError:
                    declared = 0
                if declared > max_bytes:
                    raise ProviderResponseError(
                        f"{provider_name} payload size {declared} bytes exceeds limit {max_bytes}"
                    )

            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise ProviderResponseError(
                        f"{provider_name} download exceeded maximum bound of {max_bytes} bytes"
                    )
                chunks.append(chunk)
            return b"".join(chunks)
    except httpx.TimeoutException as exc:
        raise ProviderTransportError(f"{provider_name} request timed out: {exc}") from exc
    except httpx.TransportError as exc:
        raise ProviderTransportError(f"{provider_name} transport error: {exc}") from exc
