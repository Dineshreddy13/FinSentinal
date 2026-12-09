"""Manual Alpha Vantage feasibility & BSE/NSE comparison script.

Run explicitly from `backend/`:
    uv run python scripts/evaluate_alphavantage.py

Uses ALPHA_VANTAGE_API_KEY from `.env`/env if configured; never logs credentials.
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
    from app.integrations.market_data import AlphaVantageAdapter, NSEMarketDataMCPAdapter
    from app.services.provider_feasibility import evaluate_alpha_vantage_feasibility

    settings = get_settings()
    nse_adapter = NSEMarketDataMCPAdapter(settings)
    async with AlphaVantageAdapter(settings) as av_adapter:
        report = await evaluate_alpha_vantage_feasibility(
            av_adapter,
            nse_adapter,
            symbols=("RELIANCE", "INFY", "TCS"),
        )
    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    asyncio.run(main())
