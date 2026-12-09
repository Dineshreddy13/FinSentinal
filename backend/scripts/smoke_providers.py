"""Manual live connectivity smoke-test script for external data providers.

Run explicitly from `backend/`:
    uv run python scripts/smoke_providers.py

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
    from app.integrations.news import GDELTDocAdapter, NewsSearchQuery

    settings = get_settings()
    print("=== 1. NSE Market Data MCP (Streamable HTTP) ===")
    nse_adapter = NSEMarketDataMCPAdapter(settings)

    servers = await nse_adapter.discover_tools()
    for server in servers:
        tool_names = [t.name for t in server.tools]
        print(
            f"[{server.server_name}] {server.endpoint_url} -> "
            f"{len(tool_names)} tools discovered at {server.discovered_at_utc.isoformat()}"
        )
        print(f"  sample tools: {tool_names[:6]}")

    for symbol in ("RELIANCE", "INFY"):
        history = await nse_adapter.get_historical_ohlcv(symbol, months=1, end_date="today")
        latest_bar = history.bars[-1] if history.bars else None
        print(
            f"[Bhavcopy OHLCV] {history.symbol}: {history.trading_days} days "
            f"({history.from_date} -> {history.to_date}), "
            f"last_close={latest_bar.close if latest_bar else 'N/A'}, "
            f"retrieved_at_utc={history.retrieved_at_utc.isoformat()}"
        )

        quote = await nse_adapter.get_latest_quote(symbol)
        source_ts = quote.source_timestamp_utc.isoformat() if quote.source_timestamp_utc else None
        print(
            f"[CM Market Quote] {quote.symbol}: ltp={quote.last_price}, "
            f"source_ts_raw={quote.source_timestamp_raw!r}, "
            f"source_ts_utc={source_ts}, "
            f"retrieved_at_utc={quote.retrieved_at_utc.isoformat()}"
        )

    print("\n=== 2. GDELT DOC 2.0 API ===")
    async with GDELTDocAdapter(settings) as gdelt:
        queries = [
            NewsSearchQuery(query="Infosys", max_records=3, timespan="7d"),
            NewsSearchQuery(
                query="FinSentinelNonExistentTicker998877",
                max_records=3,
                timespan="7d",
            ),
        ]
        for query in queries:
            try:
                news = await gdelt.search_articles(query)
                print(
                    f"[GDELT] query={news.query!r}, returned={news.total_returned}, "
                    f"is_empty={news.is_empty}, "
                    f"retrieved_at_utc={news.retrieved_at_utc.isoformat()}"
                )
                for article in news.articles:
                    pub_ts = (
                        article.published_at_utc.isoformat() if article.published_at_utc else "N/A"
                    )
                    print(
                        f"  - {pub_ts} | {article.domain} | "
                        f"{article.source_country} | {article.title[:60]} | {article.url}"
                    )
            except ProviderError as exc:
                print(
                    f"[GDELT] query={query.query!r} failed explicitly ({type(exc).__name__}): {exc}"
                )


if __name__ == "__main__":
    asyncio.run(main())
