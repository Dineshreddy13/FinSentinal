"""Manual live Milestone 2 data-quality and provider-feasibility validation script.

Run explicitly from `backend/`:
    uv run python scripts/validate_providers.py

Outputs only aggregated validation metrics (no raw financial responses).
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
    from app.integrations.market_data import NSEMarketDataMCPAdapter
    from app.integrations.news import GDELTDocAdapter, NewsSearchQuery
    from app.services.data_quality import build_data_quality_report

    settings = get_settings()
    market_provider = NSEMarketDataMCPAdapter(settings)
    queries = [
        NewsSearchQuery(query="Reliance Industries", max_records=5, timespan="14d"),
        NewsSearchQuery(query="Infosys", max_records=5, timespan="14d"),
    ]

    async with GDELTDocAdapter(settings) as news_provider:
        report = await build_data_quality_report(
            market_provider,
            news_provider,
            symbols=("RELIANCE", "TCS", "INFY"),
            news_queries=queries,
        )

    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    asyncio.run(main())
