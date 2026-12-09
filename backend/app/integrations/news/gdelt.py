import asyncio
import json
from datetime import datetime

import httpx

from app.core.config import Settings, get_settings
from app.integrations.common import (
    AsyncRateLimiter,
    ProviderClientError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTransportError,
    RetryPolicy,
    parse_gdelt_seendate_to_utc,
    parse_retry_after,
    run_with_retries,
    utc_now,
)
from app.integrations.news.models import NewsArticle, NewsSearchQuery, NewsSearchResponse


def _format_gdelt_datetime(dt: datetime) -> str:
    return dt.strftime("%Y%m%d%H%M%S")


class GDELTDocAdapter:
    """Async adapter for GDELT DOC 2.0 article-list search."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._external_client = http_client is not None
        self._client = http_client or httpx.AsyncClient(
            timeout=self._settings.provider_timeout_seconds,
            headers={"User-Agent": self._settings.provider_user_agent},
        )
        self._semaphore = asyncio.Semaphore(self._settings.provider_max_concurrency)
        self._rate_limiter = AsyncRateLimiter(self._settings.gdelt_min_interval_seconds)
        self._retry_policy = RetryPolicy(
            max_retries=self._settings.provider_max_retries,
            base_delay_seconds=self._settings.provider_retry_base_delay_seconds,
            rate_limit_fallback_seconds=max(5.5, self._settings.gdelt_min_interval_seconds),
        )

    async def __aenter__(self) -> "GDELTDocAdapter":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the internally managed HTTP client, if any."""
        if not self._external_client:
            await self._client.aclose()

    def _build_params(self, query: NewsSearchQuery) -> dict[str, str | int]:
        query_expr = query.query.strip()
        if query.source_language:
            query_expr = f"({query_expr}) sourcelang:{query.source_language.strip()}"

        params: dict[str, str | int] = {
            "query": query_expr,
            "mode": "artlist",
            "format": "json",
            "maxrecords": query.max_records,
        }
        if query.timespan is not None:
            params["timespan"] = query.timespan
        if query.start_datetime_utc is not None:
            params["startdatetime"] = _format_gdelt_datetime(query.start_datetime_utc)
        if query.end_datetime_utc is not None:
            params["enddatetime"] = _format_gdelt_datetime(query.end_datetime_utc)
        return params

    async def search_articles(self, query: NewsSearchQuery) -> NewsSearchResponse:
        """Search recent news articles via GDELT DOC 2.0 without silent fallbacks."""
        params = self._build_params(query)

        async def _execute() -> httpx.Response:
            try:
                response = await self._client.get(
                    self._settings.gdelt_doc_api_url,
                    params=params,
                )
            except httpx.TimeoutException as exc:
                raise ProviderTransportError(f"GDELT request timed out: {exc}") from exc
            except httpx.TransportError as exc:
                raise ProviderTransportError(f"GDELT transport error: {exc}") from exc

            status_code = response.status_code
            if status_code == 429:
                retry_after = parse_retry_after(response.headers.get("retry-after"))
                detail = response.text.strip()[:300]
                raise ProviderRateLimitError(
                    f"GDELT rate limit (HTTP 429): {detail}",
                    retry_after_seconds=retry_after,
                )
            if status_code == 408:
                raise ProviderTransportError("GDELT request timeout (HTTP 408)")
            if 400 <= status_code < 500:
                raise ProviderClientError(
                    f"GDELT rejected query with HTTP {status_code}: {response.text.strip()[:300]}"
                )
            if status_code >= 500:
                raise ProviderTransportError(f"GDELT server error HTTP {status_code}")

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
            snippet = response.text.strip()[:250]
            raise ProviderResponseError(
                f"GDELT returned non-JSON response: {snippet or '<empty>'}"
            ) from exc

        if not isinstance(payload, dict):
            raise ProviderResponseError("GDELT returned non-object JSON payload")

        raw_articles = payload.get("articles")
        if raw_articles is None:
            if len(payload) == 0:
                raw_articles = []
            else:
                raise ProviderResponseError(
                    f"GDELT JSON payload missing 'articles' field: {list(payload.keys())}"
                )

        if not isinstance(raw_articles, list):
            raise ProviderResponseError("GDELT 'articles' field is not a list")

        articles: list[NewsArticle] = []
        for item in raw_articles:
            if not isinstance(item, dict):
                raise ProviderResponseError("GDELT article entry is not an object")
            raw_seen = item.get("seendate")
            published_at_utc = (
                parse_gdelt_seendate_to_utc(raw_seen)
                if isinstance(raw_seen, str) and raw_seen.strip()
                else None
            )
            articles.append(
                NewsArticle(
                    title=str(item.get("title") or "").strip(),
                    url=str(item["url"]),
                    url_mobile=item.get("url_mobile") or None,
                    domain=item.get("domain") or None,
                    language=item.get("language") or None,
                    source_country=item.get("sourcecountry") or None,
                    social_image=item.get("socialimage") or None,
                    published_at_utc=published_at_utc,
                    source_timestamp_raw=raw_seen if isinstance(raw_seen, str) else None,
                )
            )

        return NewsSearchResponse(
            query=query.query,
            articles=articles,
            total_returned=len(articles),
            is_empty=len(articles) == 0,
            retrieved_at_utc=retrieved_at,
        )
