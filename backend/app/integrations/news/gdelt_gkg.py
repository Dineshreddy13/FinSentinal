import asyncio
import hashlib
import html
import io
import re
import zipfile
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings, get_settings
from app.integrations.common import (
    AsyncRateLimiter,
    ProviderClientError,
    ProviderResponseError,
    ProviderTransportError,
    RetryPolicy,
    download_bounded_bytes,
    parse_gdelt_seendate_to_utc,
    raise_for_provider_status,
    run_with_retries,
    utc_now,
)
from app.integrations.news.dedup import canonicalize_url, compute_stable_article_id
from app.integrations.news.models import (
    GKGFeedResult,
    GKGTone,
    GKGUpdateEntry,
    NewsArticle,
    NewsSearchQuery,
    NewsSearchResponse,
)

# Official GDELT 2.0 GKG V2.1 27-column indices
_IDX_RECORD_ID = 0
_IDX_DATE = 1
_IDX_SOURCE_COMMON_NAME = 3
_IDX_DOCUMENT_ID = 4
_IDX_V1_THEMES = 7
_IDX_V2_THEMES = 8
_IDX_V1_ORGS = 13
_IDX_V2_ORGS = 14
_IDX_TONE = 15
_IDX_SHARING_IMAGE = 18
_IDX_EXTRAS = 26

_PAGE_TITLE_RE = re.compile(r"<PAGE_TITLE>(.*?)</PAGE_TITLE>", re.DOTALL | re.IGNORECASE)


def parse_lastupdate_gkg_entry(lastupdate_text: str) -> GKGUpdateEntry:
    """Parse the `.gkg.csv.zip` line from GDELT `lastupdate.txt`."""
    for raw_line in lastupdate_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 3:
            continue
        size_str, md5_hex, url = parts
        if ".gkg.csv.zip" not in url.lower():
            continue
        try:
            size_bytes = int(size_str)
        except ValueError as exc:
            raise ProviderResponseError(
                f"Invalid GKG file size in lastupdate.txt: {size_str}"
            ) from exc
        if len(md5_hex) != 32:
            raise ProviderResponseError(f"Invalid GKG MD5 checksum in lastupdate.txt: {md5_hex}")

        ts_utc = None
        filename = urlsplit(url).path.rsplit("/", 1)[-1]
        ts_prefix = filename.split(".", 1)[0]
        if len(ts_prefix) == 14 and ts_prefix.isdigit():
            ts_utc = parse_gdelt_seendate_to_utc(ts_prefix)

        return GKGUpdateEntry(
            size_bytes=size_bytes,
            md5_checksum=md5_hex.lower(),
            url=url,
            timestamp_utc=ts_utc,
        )

    raise ProviderResponseError("GDELT lastupdate.txt did not contain a .gkg.csv.zip entry")


def _parse_semicolon_entities(raw_v1: str, raw_v2: str) -> list[str]:
    """Extract unique theme or organization tokens from V1 or offset-annotated V2 fields."""
    seen: list[str] = []
    seen_set: set[str] = set()
    source = raw_v1.strip() or raw_v2.strip()
    if not source:
        return seen
    for token in source.split(";"):
        clean = token.split(",", 1)[0].strip()
        if clean and clean not in seen_set:
            seen_set.add(clean)
            seen.append(clean)
    return seen


def _parse_tone(raw_tone: str) -> GKGTone | None:
    if not raw_tone.strip():
        return None
    parts = [p.strip() for p in raw_tone.split(",")]
    if len(parts) < 4:
        return None
    try:
        return GKGTone(
            tone=float(parts[0]),
            positive_score=float(parts[1]),
            negative_score=float(parts[2]),
            polarity=float(parts[3]),
            activity_ref_density=float(parts[4]) if len(parts) > 4 and parts[4] else None,
            self_group_ref_density=float(parts[5]) if len(parts) > 5 and parts[5] else None,
            word_count=int(float(parts[6])) if len(parts) > 6 and parts[6] else None,
        )
    except ValueError:
        return None


def _extract_page_title(extras: str) -> str | None:
    if not extras:
        return None
    match = _PAGE_TITLE_RE.search(extras)
    if not match:
        return None
    cleaned = html.unescape(match.group(1)).strip()
    return cleaned or None


def parse_gkg_tsv_line(line: str) -> NewsArticle | None:
    """Parse one 27-column GDELT 2.0 GKG line into a normalized NewsArticle."""
    if not line.strip():
        return None
    cols = line.rstrip("\r\n").split("\t")
    if len(cols) < 16:
        raise ProviderResponseError(
            f"GDELT GKG row has {len(cols)} columns; expected >= 16 (27-column V2.1 schema)"
        )

    doc_url = cols[_IDX_DOCUMENT_ID].strip()
    if not doc_url or not doc_url.lower().startswith(("http://", "https://")):
        return None

    record_id = cols[_IDX_RECORD_ID].strip()
    raw_date = cols[_IDX_DATE].strip()
    published_at_utc = parse_gdelt_seendate_to_utc(raw_date) if raw_date else None
    domain = cols[_IDX_SOURCE_COMMON_NAME].strip() or urlsplit(doc_url).hostname
    themes = _parse_semicolon_entities(
        cols[_IDX_V1_THEMES], cols[_IDX_V2_THEMES] if len(cols) > _IDX_V2_THEMES else ""
    )
    organizations = _parse_semicolon_entities(
        cols[_IDX_V1_ORGS], cols[_IDX_V2_ORGS] if len(cols) > _IDX_V2_ORGS else ""
    )
    tone = _parse_tone(cols[_IDX_TONE])
    social_image = (
        cols[_IDX_SHARING_IMAGE].strip() or None if len(cols) > _IDX_SHARING_IMAGE else None
    )
    extras = cols[_IDX_EXTRAS] if len(cols) > _IDX_EXTRAS else ""
    title = _extract_page_title(extras) or doc_url

    canonical = canonicalize_url(doc_url)
    stable_id = compute_stable_article_id(
        canonical_url=canonical,
        title=title,
        source_timestamp_raw=raw_date or None,
        feed_id="gdelt_gkg_v2",
        upstream_id=record_id or None,
    )

    return NewsArticle(
        title=title,
        url=doc_url,
        external_id=record_id or None,
        canonical_url=canonical,
        stable_id=stable_id,
        source_name=domain or "GDELT GKG",
        feed_id="gdelt_gkg_v2",
        domain=domain,
        social_image=social_image,
        organizations=organizations,
        themes=themes,
        tone=tone,
        published_at_utc=published_at_utc,
        source_timestamp_raw=raw_date or None,
    )


class GDELTGKGAdapter:
    """Incremental GDELT 2.0 GKG feed adapter using `lastupdate.txt` + MD5 verification."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        prefer_https: bool = True,
    ) -> None:
        self._settings = settings or get_settings()
        self._external_client = http_client is not None
        self._prefer_https = prefer_https
        self._client = http_client or httpx.AsyncClient(
            timeout=self._settings.gdelt_gkg_timeout_seconds,
            follow_redirects=True,
            headers={"User-Agent": self._settings.provider_user_agent},
        )
        self._semaphore = asyncio.Semaphore(self._settings.provider_max_concurrency)
        self._rate_limiter = AsyncRateLimiter(1.0)
        self._retry_policy = RetryPolicy(
            max_retries=self._settings.provider_max_retries,
            base_delay_seconds=self._settings.provider_retry_base_delay_seconds,
        )

    async def __aenter__(self) -> "GDELTGKGAdapter":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close internally managed HTTP client, if any."""
        if not self._external_client:
            await self._client.aclose()

    async def fetch_lastupdate(self) -> GKGUpdateEntry:
        """Fetch `lastupdate.txt` and extract the latest `.gkg.csv.zip` metadata."""

        async def _op() -> httpx.Response:
            try:
                response = await self._client.get(self._settings.gdelt_gkg_lastupdate_url)
            except httpx.TimeoutException as exc:
                raise ProviderTransportError(f"GDELT lastupdate.txt timed out: {exc}") from exc
            except httpx.TransportError as exc:
                raise ProviderTransportError(
                    f"GDELT lastupdate.txt transport error: {exc}"
                ) from exc
            raise_for_provider_status(response, provider_name="GDELT GKG")
            return response

        response = await run_with_retries(
            _op,
            policy=self._retry_policy,
            semaphore=self._semaphore,
            rate_limiter=self._rate_limiter,
        )
        return parse_lastupdate_gkg_entry(response.text)

    def _resolve_url(self, raw_url: str) -> str:
        if self._prefer_https and raw_url.startswith("http://"):
            return raw_url.replace("http://", "https://", 1)
        return raw_url

    async def _download_gkg_zip(self, target_url: str) -> bytes:
        async def _download() -> bytes:
            return await download_bounded_bytes(
                self._client,
                target_url,
                max_bytes=self._settings.gdelt_gkg_max_download_bytes,
                provider_name="GDELT GKG",
            )

        return await run_with_retries(
            _download,
            policy=self._retry_policy,
            semaphore=self._semaphore,
            rate_limiter=self._rate_limiter,
        )

    async def fetch_latest_gkg(
        self,
        *,
        max_records: int | None = None,
    ) -> GKGFeedResult:
        """Download only the latest GKG file, verify MD5 checksum, and parse rows.

        If downloading the advertised `.gkg.csv.zip` file fails with HTTP 404, performs
        one bounded refresh of `lastupdate.txt` and retries once without touching the
        historical archive.
        """
        entry = await self.fetch_lastupdate()
        target_url = self._resolve_url(entry.url)
        manifest_refreshed = False

        try:
            zip_bytes = await self._download_gkg_zip(target_url)
        except ProviderClientError as exc:
            if "HTTP 404" not in str(exc):
                raise
            # Bounded single manifest refresh on temporary 404 propagation lag
            refreshed_entry = await self.fetch_lastupdate()
            manifest_refreshed = True
            entry = refreshed_entry
            target_url = self._resolve_url(entry.url)
            zip_bytes = await self._download_gkg_zip(target_url)

        retrieved_at = utc_now()
        ingestion_delay = (
            round(max(0.0, (retrieved_at - entry.timestamp_utc).total_seconds()), 2)
            if entry.timestamp_utc is not None
            else None
        )

        actual_md5 = hashlib.md5(zip_bytes).hexdigest().lower()
        if actual_md5 != entry.md5_checksum.lower():
            raise ProviderResponseError(
                f"GDELT GKG MD5 checksum mismatch: expected {entry.md5_checksum}, got {actual_md5}"
            )

        record_limit = (
            max_records if max_records is not None else self._settings.gdelt_gkg_max_records
        )
        articles: list[NewsArticle] = []
        total_rows = 0

        try:
            with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                names = zf.namelist()
                if not names:
                    raise ProviderResponseError("GDELT GKG archive contains no files")
                info = zf.getinfo(names[0])
                if info.file_size > self._settings.gdelt_gkg_max_uncompressed_bytes:
                    raise ProviderResponseError(
                        f"GDELT GKG uncompressed size {info.file_size} exceeds limit "
                        f"{self._settings.gdelt_gkg_max_uncompressed_bytes}"
                    )
                with zf.open(info) as member:
                    wrapper = io.TextIOWrapper(member, encoding="utf-8", errors="replace")
                    for line in wrapper:
                        if not line.strip():
                            continue
                        total_rows += 1
                        parsed = parse_gkg_tsv_line(line)
                        if parsed is not None and len(articles) < record_limit:
                            articles.append(parsed)
        except zipfile.BadZipFile as exc:
            raise ProviderResponseError(
                f"GDELT GKG download is not a valid zip file: {exc}"
            ) from exc

        return GKGFeedResult(
            feed_url=target_url,
            md5_expected=entry.md5_checksum.lower(),
            md5_actual=actual_md5,
            downloaded_bytes=len(zip_bytes),
            total_rows_parsed=total_rows,
            articles=articles,
            manifest_timestamp_utc=entry.timestamp_utc,
            manifest_refreshed=manifest_refreshed,
            ingestion_delay_seconds=ingestion_delay,
            retrieved_at_utc=retrieved_at,
        )

    async def search_articles(self, query: NewsSearchQuery) -> NewsSearchResponse:
        """Filter the latest incremental GKG snapshot by query terms (implements NewsProvider)."""
        feed = await self.fetch_latest_gkg(max_records=self._settings.gdelt_gkg_max_records)
        needle = query.query.strip().lower()
        matched: list[NewsArticle] = []
        for article in feed.articles:
            haystack = " ".join(
                [
                    article.title,
                    article.url,
                    " ".join(article.organizations),
                    " ".join(article.themes),
                ]
            ).lower()
            if needle in haystack:
                matched.append(article)
            if len(matched) >= query.max_records:
                break

        return NewsSearchResponse(
            provider="gdelt_gkg_v2",
            query=query.query,
            articles=matched,
            total_returned=len(matched),
            is_empty=len(matched) == 0,
            retrieved_at_utc=feed.retrieved_at_utc,
        )
