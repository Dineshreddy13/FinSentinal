import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.integrations.common import (
    AsyncRateLimiter,
    ProviderClientError,
    ProviderRateLimitError,
    ProviderTransportError,
    RetryPolicy,
    parse_gdelt_seendate_to_utc,
    parse_ist_timestamp_to_utc,
    parse_retry_after,
    run_with_retries,
)


def test_parse_retry_after_numeric_and_http_date() -> None:
    assert parse_retry_after(None) is None
    assert parse_retry_after("  ") is None
    assert parse_retry_after("12") == 12.0
    assert parse_retry_after("-3") == 0.0

    now = datetime(2026, 12, 9, 12, 0, 0, tzinfo=UTC)
    target = now + timedelta(seconds=25)
    http_date = target.strftime("%a, %d %b %Y %H:%M:%S GMT")
    assert parse_retry_after(http_date, now=now) == pytest.approx(25.0, abs=1.0)


def test_timestamp_parsers_convert_to_utc() -> None:
    ist_utc = parse_ist_timestamp_to_utc("2026-12-09 16:00:28")
    assert ist_utc == datetime(2026, 12, 9, 10, 30, 28, tzinfo=UTC)

    gdelt_utc = parse_gdelt_seendate_to_utc("20261209T143000Z")
    assert gdelt_utc == datetime(2026, 12, 9, 14, 30, 0, tzinfo=UTC)


def test_rate_limiter_enforces_minimum_interval() -> None:
    now = 100.0
    slept: list[float] = []

    def fake_clock() -> float:
        return now

    async def fake_sleep(seconds: float) -> None:
        nonlocal now
        slept.append(seconds)
        now += seconds

    async def _run() -> None:
        limiter = AsyncRateLimiter(5.0, clock=fake_clock, sleeper=fake_sleep)
        await limiter.acquire()
        await limiter.acquire()
        now_advance = 2.0
        nonlocal now
        now += now_advance
        await limiter.acquire()

    asyncio.run(_run())
    assert slept == [5.0, 3.0]


def test_run_with_retries_never_retries_permanent_client_error() -> None:
    calls = 0
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    async def failing_op() -> str:
        nonlocal calls
        calls += 1
        raise ProviderClientError("bad request")

    async def _run() -> None:
        await run_with_retries(
            failing_op,
            policy=RetryPolicy(max_retries=3),
            sleeper=fake_sleep,
        )

    with pytest.raises(ProviderClientError, match="bad request"):
        asyncio.run(_run())

    assert calls == 1
    assert slept == []


def test_run_with_retries_honors_retry_after_and_recovers() -> None:
    calls = 0
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    async def flaky_op() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ProviderRateLimitError("429", retry_after_seconds=7.0)
        if calls == 2:
            raise ProviderTransportError("503")
        return "ok"

    result = asyncio.run(
        run_with_retries(
            flaky_op,
            policy=RetryPolicy(max_retries=3, base_delay_seconds=1.0),
            sleeper=fake_sleep,
        )
    )
    assert result == "ok"
    assert calls == 3
    assert slept == [7.0, 2.0]
