"""Manual live Milestone 3 smoke-test script (Calendar, GDELT GKG, and Official RSS).

Run explicitly from `backend/`:
    uv run python scripts/smoke_milestone3.py

Never imported or executed during automated `pytest` runs.
"""

import asyncio
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


async def main() -> None:
    from app.core.config import get_settings
    from app.integrations.common import ProviderError
    from app.integrations.market_data import NSEMarketDataMCPAdapter
    from app.integrations.news import (
        GDELTGKGAdapter,
        OfficialRSSAdapter,
        deduplicate_articles,
    )
    from app.services.data_quality import validate_nse_historical_six_months
    from app.services.trading_calendar import NSETradingCalendar

    settings = get_settings()

    print("=== 1. NSE 2026 Trading Calendar & Historical Gap Classification ===")
    calendar = NSETradingCalendar()
    market_provider = NSEMarketDataMCPAdapter(settings)
    hist_results, _, _ = await validate_nse_historical_six_months(
        market_provider,
        ("RELIANCE",),
        calendar=calendar,
        fail_on_missing_sessions=False,
    )
    rel = hist_results[0]
    print(
        f"[Calendar] {calendar.metadata.exchange} {calendar.metadata.year} "
        f"(circular {calendar.metadata.circular_reference}): "
        f"bars={rel.bar_count}, expected_trading_days={rel.expected_trading_days_count}, "
        f"holidays_observed={rel.holidays_observed_count}, "
        f"special_sessions={rel.special_sessions_count}, "
        f"missing_trading_sessions={rel.missing_trading_session_count} "
        f"({rel.missing_trading_sessions_sample})"
    )

    print("\n=== 2. GDELT 2.0 Incremental GKG Feed ===")
    async with GDELTGKGAdapter(settings) as gkg:
        try:
            entry = await gkg.fetch_lastupdate()
            print(
                f"[GKG lastupdate.txt] url={entry.url}, size={entry.size_bytes}, "
                f"md5={entry.md5_checksum}, ts={entry.timestamp_utc}"
            )
            feed = await gkg.fetch_latest_gkg(max_records=5)
            print(
                f"[GKG Feed] md5_verified={feed.md5_actual == feed.md5_expected}, "
                f"bytes={feed.downloaded_bytes}, rows_parsed={feed.total_rows_parsed}, "
                f"sample_returned={len(feed.articles)}"
            )
        except ProviderError as exc:
            print(f"[GKG Feed] Unavailable/blocked explicitly ({type(exc).__name__}): {exc}")

    print("\n=== 3. Official RSS Feeds (NSE & RBI) ===")
    async with OfficialRSSAdapter(settings) as rss:
        combined = []
        for feed_cfg in rss.list_feeds():
            try:
                res = await rss.fetch_feed(feed_cfg.feed_id, max_items=3)
                combined.extend(res.articles)
                sample = res.articles[0] if res.articles else None
                pub = (
                    sample.published_at_utc.isoformat()
                    if sample and sample.published_at_utc
                    else None
                )
                title_preview = sample.title[:50] if sample else None
                print(
                    f"[RSS {res.feed_id}] source={res.source_name!r}, "
                    f"returned={res.total_returned}, sample_title={title_preview!r}, "
                    f"sample_pub_utc={pub}"
                )
            except ProviderError as exc:
                print(f"[RSS {feed_cfg.feed_id}] Failed ({type(exc).__name__}): {exc}")

        unique_articles, removed = deduplicate_articles(combined)
        print(
            f"[Deduplication] total_collected={len(combined)}, "
            f"unique={len(unique_articles)}, duplicates_removed={removed}"
        )


if __name__ == "__main__":
    asyncio.run(main())
