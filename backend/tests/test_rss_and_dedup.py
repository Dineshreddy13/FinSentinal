import asyncio
from datetime import UTC, datetime

import httpx
import pytest

from app.core.config import Settings
from app.integrations.common import ProviderClientError, ProviderResponseError
from app.integrations.news import (
    OfficialRSSAdapter,
    RSSFeedConfig,
    deduplicate_articles,
)


def _test_settings() -> Settings:
    return Settings(
        rss_min_interval_seconds=0.0,
        provider_max_retries=1,
        provider_retry_base_delay_seconds=0.01,
    )


def test_rss_adapter_parses_nse_and_rbi_formats_and_missing_optional_fields() -> None:
    nse_xml = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0">
  <channel>
    <title>NSE News - Latest Announcements</title>
    <item>
      <title>Infosys Limited</title>
      <link>https://nsearchives.nseindia.com/corporate/INFY_filing.pdf?utm_source=rss</link>
      <description>Infosys Limited has informed the Exchange about Board Meeting.</description>
      <pubDate>09-Dec-2026 22:04:57</pubDate>
    </item>
    <item>
      <title>Minimal Item Without Optional Fields</title>
      <link>https://nsearchives.nseindia.com/corporate/MIN_filing.pdf</link>
    </item>
  </channel>
</rss>"""

    rbi_xml = """\ufeff<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0">
  <channel>
    <title>PRESS RELEASES FROM RBI</title>
    <item>
      <title><![CDATA[Second Meeting of Payments Regulatory Board]]></title>
      <description><![CDATA[<table><tr><td>
        <p>PRB met today in <b>Mumbai</b>.</p>
      </td></tr></table>]]></description>
      <link>https://www.rbi.org.in/scripts/BS_PressReleaseDisplay.aspx?prid=64162</link>
      <pubDate>Wed, 09 Dec 2026 18:30:00</pubDate>
    </item>
  </channel>
</rss>"""

    def handler(request: httpx.Request) -> httpx.Response:
        if "Online_announcements.xml" in str(request.url):
            return httpx.Response(200, text=nse_xml)
        if "pressreleases_rss.xml" in str(request.url):
            return httpx.Response(200, text=rbi_xml)
        return httpx.Response(404)

    feeds = {
        "nse_corporate_announcements": RSSFeedConfig(
            feed_id="nse_corporate_announcements",
            source_name="NSE India",
            directory_url="https://www.nseindia.com/market-data/rss-feeds",
            feed_url="https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml",
        ),
        "rbi_press_releases": RSSFeedConfig(
            feed_id="rbi_press_releases",
            source_name="Reserve Bank of India",
            directory_url="https://www.rbi.org.in/Scripts/rss.aspx",
            feed_url="https://rbi.org.in/pressreleases_rss.xml",
        ),
    }
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OfficialRSSAdapter(_test_settings(), feeds=feeds, http_client=client)

    results = asyncio.run(adapter.fetch_all_feeds())
    assert len(results) == 2

    nse_res = results[0]
    assert nse_res.total_returned == 2
    assert nse_res.articles[0].source_name == "NSE India"
    assert nse_res.articles[0].feed_id == "nse_corporate_announcements"
    assert (
        nse_res.articles[0].canonical_url
        == "https://nsearchives.nseindia.com/corporate/INFY_filing.pdf"
    )
    # 22:04:57 IST == 16:34:57 UTC
    assert nse_res.articles[0].published_at_utc == datetime(2026, 12, 9, 16, 34, 57, tzinfo=UTC)
    assert nse_res.articles[1].summary is None
    assert nse_res.articles[1].published_at_utc is None

    rbi_res = results[1]
    assert rbi_res.articles[0].summary == "PRB met today in Mumbai."
    assert rbi_res.articles[0].published_at_utc == datetime(2026, 12, 9, 13, 0, 0, tzinfo=UTC)


def test_rss_directory_discovery_and_error_handling() -> None:
    html_page = """
    <html><body>
      <a href="/content/RSS/Online_announcements.xml">Corporate Announcements</a>
      <a href="/content/RSS/Financial_Results.xml">Financial Results</a>
    </body></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("rss-feeds"):
            return httpx.Response(200, text=html_page)
        if "bad.xml" in str(request.url):
            return httpx.Response(200, text="<rss><unclosed></rss>")
        return httpx.Response(404)

    feeds = {
        "bad": RSSFeedConfig(
            feed_id="bad",
            source_name="Test",
            directory_url="https://www.nseindia.com/market-data/rss-feeds",
            feed_url="https://example.com/bad.xml",
        ),
        "missing": RSSFeedConfig(
            feed_id="missing",
            source_name="Test",
            directory_url="https://www.nseindia.com/market-data/rss-feeds",
            feed_url="https://example.com/missing.xml",
        ),
    }
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OfficialRSSAdapter(_test_settings(), feeds=feeds, http_client=client)

    discovered = asyncio.run(
        adapter.discover_feed_urls("https://www.nseindia.com/market-data/rss-feeds")
    )
    assert discovered == [
        "https://www.nseindia.com/content/RSS/Online_announcements.xml",
        "https://www.nseindia.com/content/RSS/Financial_Results.xml",
    ]

    with pytest.raises(ProviderResponseError, match="invalid XML"):
        asyncio.run(adapter.fetch_feed("bad"))

    with pytest.raises(ProviderClientError, match="HTTP 404"):
        asyncio.run(adapter.fetch_feed("missing"))


def test_deduplicate_articles_preserves_distinct_filings_and_collapses_cross_feed() -> None:
    portal_xml = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0">
  <channel>
    <item>
      <title>Company A Limited</title>
      <link>https://www.nseindia.com/companies-listing/corporate-filings-financial-results</link>
      <pubDate>03-Nov-2026 10:29:23</pubDate>
    </item>
    <item>
      <title>Company A Limited</title>
      <link>https://www.nseindia.com/companies-listing/corporate-filings-financial-results</link>
      <pubDate>03-Nov-2026 10:00:35</pubDate>
    </item>
  </channel>
</rss>"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=portal_xml)

    feeds = {
        "nse_financial_results": RSSFeedConfig(
            feed_id="nse_financial_results",
            source_name="NSE India",
            directory_url="https://www.nseindia.com/market-data/rss-feeds",
            feed_url="https://nsearchives.nseindia.com/content/RSS/Financial_Results.xml",
        )
    }
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = OfficialRSSAdapter(_test_settings(), feeds=feeds, http_client=client)
    res = asyncio.run(adapter.fetch_feed("nse_financial_results"))

    # Duplicate exact first item (same stable_id) + add cross-feed item with same canonical_url
    dup_same = res.articles[0].model_copy()
    cross_feed = res.articles[0].model_copy(
        update={
            "feed_id": "gdelt_gkg_v2",
            "stable_id": "different-upstream-id",
            "url": "https://nseindia.com/companies-listing/corporate-filings-financial-results/?utm_source=x",
            "canonical_url": "https://nseindia.com/companies-listing/corporate-filings-financial-results",
        }
    )

    unique, removed = deduplicate_articles([res.articles[0], res.articles[1], dup_same, cross_feed])
    assert len(unique) == 2
    assert removed == 2
