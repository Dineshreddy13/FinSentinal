import asyncio
from datetime import UTC, datetime

import httpx
import pytest

from app.core.config import Settings
from app.integrations.common import (
    ProviderClientError,
    ProviderRateLimitError,
    ProviderResponseError,
)
from app.integrations.news import GDELTDocAdapter, NewsSearchQuery


def _test_settings() -> Settings:
    return Settings(
        gdelt_min_interval_seconds=0.0,
        provider_max_retries=2,
        provider_retry_base_delay_seconds=0.01,
        provider_timeout_seconds=5.0,
    )


def test_search_articles_parses_company_news_and_timestamps() -> None:
    captured_params: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_params.update(dict(request.url.params))
        return httpx.Response(
            200,
            json={
                "articles": [
                    {
                        "url": "https://example.com/infosys-q3",
                        "url_mobile": "https://m.example.com/infosys-q3",
                        "title": "Infosys expands cloud partnership",
                        "seendate": "20261209T114500Z",
                        "socialimage": "https://example.com/img.jpg",
                        "domain": "example.com",
                        "language": "English",
                        "sourcecountry": "India",
                    }
                ]
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GDELTDocAdapter(_test_settings(), http_client=client)

    result = asyncio.run(
        adapter.search_articles(NewsSearchQuery(query="Infosys", max_records=5, timespan="7d"))
    )

    assert captured_params["mode"] == "artlist"
    assert captured_params["format"] == "json"
    assert captured_params["maxrecords"] == "5"
    assert captured_params["timespan"] == "7d"
    assert result.is_empty is False
    assert result.total_returned == 1
    article = result.articles[0]
    assert article.url == "https://example.com/infosys-q3"
    assert article.domain == "example.com"
    assert article.source_country == "India"
    assert article.source_timestamp_raw == "20261209T114500Z"
    assert article.published_at_utc == datetime(2026, 12, 9, 11, 45, 0, tzinfo=UTC)
    assert result.retrieved_at_utc.tzinfo == UTC


def test_search_articles_handles_empty_results() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GDELTDocAdapter(_test_settings(), http_client=client)

    result = asyncio.run(adapter.search_articles(NewsSearchQuery(query="NoSuchCompanyXYZ")))
    assert result.is_empty is True
    assert result.total_returned == 0
    assert result.articles == []


def test_search_articles_never_retries_permanent_4xx() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(400, text="Invalid query syntax")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GDELTDocAdapter(_test_settings(), http_client=client)

    with pytest.raises(ProviderClientError, match="HTTP 400"):
        asyncio.run(adapter.search_articles(NewsSearchQuery(query="Infosys")))

    assert calls == 1


def test_search_articles_retries_429_and_surfaces_rate_limit_when_exhausted() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            429,
            headers={"Retry-After": "0.01"},
            text="Please limit requests to one every 5 seconds",
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GDELTDocAdapter(_test_settings(), http_client=client)

    with pytest.raises(ProviderRateLimitError):
        asyncio.run(adapter.search_articles(NewsSearchQuery(query="Infosys")))

    assert calls == 3


def test_search_articles_rejects_non_json_200_error_text() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="Your query was too short or too general.")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GDELTDocAdapter(_test_settings(), http_client=client)

    with pytest.raises(ProviderResponseError, match="non-JSON"):
        asyncio.run(adapter.search_articles(NewsSearchQuery(query="IT")))


def test_news_search_query_rejects_simultaneous_timespan_and_dates() -> None:
    with pytest.raises(ValueError, match="not both"):
        NewsSearchQuery(
            query="Reliance",
            timespan="7d",
            start_datetime_utc=datetime(2026, 12, 1, tzinfo=UTC),
        )
