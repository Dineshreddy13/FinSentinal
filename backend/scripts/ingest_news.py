"""Manual CLI command for news persistence and ingestion.

Run explicitly from `backend/`:
    uv run python scripts/ingest_news.py --source all --gkg-limit 50 --rss-limit 10
    uv run python scripts/ingest_news.py --source rss --feed rbi_press_releases --rss-limit 5
"""

import argparse
import asyncio
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FinSentinel manual news ingestion CLI.")
    parser.add_argument(
        "--source",
        choices=("all", "gkg", "rss"),
        default="all",
        help="Which news source group to ingest (default: all).",
    )
    parser.add_argument(
        "--feed",
        action="append",
        dest="feeds",
        default=None,
        help="Specific RSS feed_id to ingest (repeatable).",
    )
    parser.add_argument(
        "--gkg-limit",
        type=int,
        default=None,
        help="Maximum GKG records to parse from the latest snapshot.",
    )
    parser.add_argument(
        "--rss-limit",
        type=int,
        default=None,
        help="Maximum items per RSS feed to examine.",
    )
    return parser.parse_args()


async def _run() -> None:
    from app.services.news_ingestion import NewsIngestionService

    args = _parse_args()
    service = NewsIngestionService()
    summary = await service.ingest_all(
        include_gkg=args.source in ("all", "gkg"),
        include_rss=args.source in ("all", "rss"),
        rss_feed_ids=args.feeds,
        gkg_max_records=args.gkg_limit,
        rss_max_items_per_feed=args.rss_limit,
    )
    print(summary.model_dump_json(indent=2))


if __name__ == "__main__":
    asyncio.run(_run())
