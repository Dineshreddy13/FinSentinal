import asyncio
import html
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx

from app.core.config import Settings, get_settings
from app.integrations.common import (
    AsyncRateLimiter,
    ProviderClientError,
    ProviderResponseError,
    RetryPolicy,
    download_bounded_bytes,
    parse_iso_utc,
    run_with_retries,
    utc_now,
)
from app.integrations.news.dedup import canonicalize_url, compute_stable_article_id
from app.integrations.news.models import NewsArticle, RSSFeedConfig, RSSFeedResult

OFFICIAL_RSS_FEEDS: dict[str, RSSFeedConfig] = {
    "nse_corporate_announcements": RSSFeedConfig(
        feed_id="nse_corporate_announcements",
        source_name="NSE India",
        directory_url="https://www.nseindia.com/market-data/rss-feeds",
        feed_url="https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml",
        default_timezone="Asia/Kolkata",
    ),
    "nse_financial_results": RSSFeedConfig(
        feed_id="nse_financial_results",
        source_name="NSE India",
        directory_url="https://www.nseindia.com/market-data/rss-feeds",
        feed_url="https://nsearchives.nseindia.com/content/RSS/Financial_Results.xml",
        default_timezone="Asia/Kolkata",
    ),
    "rbi_press_releases": RSSFeedConfig(
        feed_id="rbi_press_releases",
        source_name="Reserve Bank of India",
        directory_url="https://www.rbi.org.in/Scripts/rss.aspx",
        feed_url="https://rbi.org.in/pressreleases_rss.xml",
        default_timezone="Asia/Kolkata",
    ),
    "rbi_notifications": RSSFeedConfig(
        feed_id="rbi_notifications",
        source_name="Reserve Bank of India",
        directory_url="https://www.rbi.org.in/Scripts/rss.aspx",
        feed_url="https://rbi.org.in/notifications_rss.xml",
        default_timezone="Asia/Kolkata",
    ),
}

_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}
_WHITESPACE_RE = re.compile(r"\s+")


_BLOCK_TAGS = frozenset({"br", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "p", "td", "tr"})


class _HTMLTextExtractor(HTMLParser):
    """Strip HTML tags from feed-provided descriptions into clean plain text."""

    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in _BLOCK_TAGS:
            self._parts.append(" ")

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def get_text(self) -> str:
        joined = "".join(self._parts)
        return _WHITESPACE_RE.sub(" ", html.unescape(joined)).strip()


class _RSSDirectoryLinkExtractor(HTMLParser):
    """Extract XML RSS feed hrefs from an official RSS directory page."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag.lower() == "a":
            href = attr_map.get("href") or ""
            if ".xml" in href.lower() or "rss" in href.lower():
                self.links.append(href)
        elif tag.lower() == "link" and (attr_map.get("type") or "").lower() in {
            "application/rss+xml",
            "application/atom+xml",
        }:
            href = attr_map.get("href") or ""
            if href:
                self.links.append(href)


def _strip_html(raw: str | None) -> str | None:
    if not raw or not raw.strip():
        return None
    extractor = _HTMLTextExtractor()
    extractor.feed(raw)
    extractor.close()
    text = extractor.get_text()
    return text or None


def parse_rss_timestamp_to_utc(
    raw: str | None,
    *,
    default_timezone: str = "Asia/Kolkata",
) -> datetime | None:
    """Parse RFC 2822, NSE (`%d-%b-%Y %H:%M:%S`), or ISO timestamps into UTC."""
    if not raw or not raw.strip():
        return None
    cleaned = raw.strip()
    tz = ZoneInfo(default_timezone)

    try:
        parsed = parsedate_to_datetime(cleaned)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=tz)
        return parsed.astimezone(UTC)
    except (TypeError, ValueError):
        pass

    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%m-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=tz).astimezone(UTC)
        except ValueError:
            continue

    try:
        parsed = parse_iso_utc(cleaned)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=tz)
        return parsed.astimezone(UTC)
    except ValueError:
        return None


def _child_text(element: ET.Element, tag: str) -> str | None:
    node = element.find(tag)
    if node is None or node.text is None:
        return None
    stripped = node.text.strip()
    return stripped or None


def parse_rss_xml(
    xml_text: str,
    *,
    feed: RSSFeedConfig,
    max_items: int | None = None,
) -> list[NewsArticle]:
    """Parse RSS 2.0 or Atom XML text into normalized NewsArticle objects."""
    cleaned_xml = xml_text.lstrip("\ufeff").strip()
    if not cleaned_xml:
        raise ProviderResponseError(f"RSS feed {feed.feed_id} returned empty XML body")

    try:
        root = ET.fromstring(cleaned_xml)
    except ET.ParseError as exc:
        raise ProviderResponseError(f"RSS feed {feed.feed_id} returned invalid XML: {exc}") from exc

    articles: list[NewsArticle] = []

    rss_items = root.findall("./channel/item")
    if rss_items:
        for item in rss_items:
            title = (_child_text(item, "title") or "").strip()
            link = (_child_text(item, "link") or "").strip()
            if not link:
                guid_text = _child_text(item, "guid") or ""
                if guid_text.lower().startswith(("http://", "https://")):
                    link = guid_text
            if not link:
                continue

            raw_pub = _child_text(item, "pubDate") or _child_text(item, "date")
            published_at_utc = parse_rss_timestamp_to_utc(
                raw_pub, default_timezone=feed.default_timezone
            )
            summary = _strip_html(_child_text(item, "description"))
            guid = _child_text(item, "guid")
            canonical = canonicalize_url(link)
            stable_id = compute_stable_article_id(
                canonical_url=canonical,
                title=title,
                source_timestamp_raw=raw_pub,
                feed_id=feed.feed_id,
                upstream_id=guid,
            )
            articles.append(
                NewsArticle(
                    title=title or link,
                    url=link,
                    external_id=guid,
                    canonical_url=canonical,
                    stable_id=stable_id,
                    summary=summary,
                    source_name=feed.source_name,
                    feed_id=feed.feed_id,
                    published_at_utc=published_at_utc,
                    source_timestamp_raw=raw_pub,
                )
            )
            if max_items is not None and len(articles) >= max_items:
                break
        return articles

    atom_entries = root.findall("./atom:entry", _ATOM_NS) or root.findall("./entry")
    for entry in atom_entries:
        title = (
            _child_text(entry, "{http://www.w3.org/2005/Atom}title")
            or _child_text(entry, "title")
            or ""
        )
        link = ""
        for link_el in entry.findall("{http://www.w3.org/2005/Atom}link") + entry.findall("link"):
            href = (link_el.attrib.get("href") or "").strip()
            if href:
                link = href
                break
        if not link:
            continue

        raw_pub = (
            _child_text(entry, "{http://www.w3.org/2005/Atom}updated")
            or _child_text(entry, "{http://www.w3.org/2005/Atom}published")
            or _child_text(entry, "updated")
            or _child_text(entry, "published")
        )
        published_at_utc = parse_rss_timestamp_to_utc(
            raw_pub, default_timezone=feed.default_timezone
        )
        summary = _strip_html(
            _child_text(entry, "{http://www.w3.org/2005/Atom}summary")
            or _child_text(entry, "summary")
        )
        atom_id = _child_text(entry, "{http://www.w3.org/2005/Atom}id") or _child_text(entry, "id")
        canonical = canonicalize_url(link)
        stable_id = compute_stable_article_id(
            canonical_url=canonical,
            title=title,
            source_timestamp_raw=raw_pub,
            feed_id=feed.feed_id,
            upstream_id=atom_id,
        )
        articles.append(
            NewsArticle(
                title=title or link,
                url=link,
                external_id=atom_id,
                canonical_url=canonical,
                stable_id=stable_id,
                summary=summary,
                source_name=feed.source_name,
                feed_id=feed.feed_id,
                published_at_utc=published_at_utc,
                source_timestamp_raw=raw_pub,
            )
        )
        if max_items is not None and len(articles) >= max_items:
            break

    return articles


class OfficialRSSAdapter:
    """Reusable asynchronous RSS provider for official NSE and RBI feeds."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        feeds: dict[str, RSSFeedConfig] | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._feeds = feeds if feeds is not None else dict(OFFICIAL_RSS_FEEDS)
        self._external_client = http_client is not None
        self._client = http_client or httpx.AsyncClient(
            timeout=self._settings.provider_timeout_seconds,
            follow_redirects=True,
            headers={"User-Agent": self._settings.provider_user_agent},
        )
        self._semaphore = asyncio.Semaphore(self._settings.provider_max_concurrency)
        self._rate_limiter = AsyncRateLimiter(self._settings.rss_min_interval_seconds)
        self._retry_policy = RetryPolicy(
            max_retries=self._settings.provider_max_retries,
            base_delay_seconds=self._settings.provider_retry_base_delay_seconds,
        )

    async def __aenter__(self) -> "OfficialRSSAdapter":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close internally managed HTTP client, if any."""
        if not self._external_client:
            await self._client.aclose()

    def list_feeds(self) -> list[RSSFeedConfig]:
        """Return configured official RSS feed definitions."""
        return list(self._feeds.values())

    async def discover_feed_urls(self, directory_url: str) -> list[str]:
        """Discover XML/RSS feed links listed on an official RSS directory page."""

        async def _download() -> bytes:
            return await download_bounded_bytes(
                self._client,
                directory_url,
                max_bytes=self._settings.rss_max_download_bytes,
                provider_name="Official RSS Directory",
            )

        raw = await run_with_retries(
            _download,
            policy=self._retry_policy,
            semaphore=self._semaphore,
            rate_limiter=self._rate_limiter,
        )
        extractor = _RSSDirectoryLinkExtractor()
        extractor.feed(raw.decode("utf-8", errors="replace"))
        extractor.close()

        resolved: list[str] = []
        seen: set[str] = set()
        for href in extractor.links:
            full = urljoin(directory_url, href.strip())
            if full not in seen:
                seen.add(full)
                resolved.append(full)
        return resolved

    async def fetch_feed(
        self,
        feed_id: str,
        *,
        max_items: int | None = None,
    ) -> RSSFeedResult:
        """Fetch and parse one configured official RSS feed."""
        feed = self._feeds.get(feed_id)
        if feed is None:
            raise ProviderClientError(f"Unknown RSS feed identifier: {feed_id}")

        async def _download() -> bytes:
            return await download_bounded_bytes(
                self._client,
                feed.feed_url,
                max_bytes=self._settings.rss_max_download_bytes,
                provider_name=f"RSS[{feed.feed_id}]",
            )

        raw = await run_with_retries(
            _download,
            policy=self._retry_policy,
            semaphore=self._semaphore,
            rate_limiter=self._rate_limiter,
        )
        retrieved_at = utc_now()
        xml_text = raw.decode("utf-8", errors="replace")
        articles = parse_rss_xml(xml_text, feed=feed, max_items=max_items)

        return RSSFeedResult(
            feed_id=feed.feed_id,
            source_name=feed.source_name,
            feed_url=feed.feed_url,
            articles=articles,
            total_returned=len(articles),
            is_empty=len(articles) == 0,
            retrieved_at_utc=retrieved_at,
        )

    async def fetch_all_feeds(
        self,
        *,
        max_items_per_feed: int | None = None,
    ) -> list[RSSFeedResult]:
        """Fetch all configured official RSS feeds sequentially/bounded."""
        results: list[RSSFeedResult] = []
        for feed_id in self._feeds:
            results.append(await self.fetch_feed(feed_id, max_items=max_items_per_feed))
        return results
