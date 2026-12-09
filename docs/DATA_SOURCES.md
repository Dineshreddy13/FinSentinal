# Data Sources & Compliance Constraints

This document records the external data sources integrated in Milestone 1, observed capabilities and limitations, configuration settings, and mandatory compliance boundaries.

## 1. NSE Market Data MCP (Streamable HTTP)

- **Role**: Primary market-data provider for NIFTY 50 equities (`NSEMarketDataMCPAdapter` via official Python `mcp` SDK `2.3.0` using Streamable HTTP).
- **Configured Endpoints**:
  - **Bhavcopy MCP**: `https://mcp.nseindia.in/bhavcopy/cm/mcp` (`NSE_MCP_BHAVCOPY_URL`) — **25 tools discovered** during live validation.
  - **CM Market MCP**: `https://mcp.nseindia.in/cmmkt/mcp` (`NSE_MCP_CMMKT_URL`) — **18 tools discovered** during live validation.
- **Validated Tools & Capabilities**:
  - `get_stock_history` (Bhavcopy): Fetches daily OHLCV bars (`symbol`, `months`, `endDate`). Verified live for `RELIANCE` and `INFY` (21 trading days per 1-month window).
  - `cm_get_stock_quote` (CM Market): Fetches latest quote (`symbol`) including `lastTradedPrice`, day OHLC, `preClosePrice`, `volume`, 52-week range, `updatedAt` (UTC), and `latestTimestamp` (NSE IST).
  - `get_bulk_quote`, `get_corporate_actions`, `get_cache_status`, `cm_get_data_status`: Discovered on live servers for future milestones.
- **Observed Limitations & Timestamp Semantics**:
  - `get_stock_history` returns up to **3 months per call** (`next_end_date` is provided for pagination) and serves **raw unadjusted prices** (`unadjusted_prices=True`); corporate actions (splits/bonuses) must be cross-checked before computing multi-period returns.
  - `cm_get_stock_quote` returns `latestTimestamp` in `Asia/Kolkata` (`YYYY-MM-DD HH:MM:SS`); the adapter converts it to UTC (`source_timestamp_utc`) while preserving `source_timestamp_raw`, `updated_at_utc`, and `retrieved_at_utc`.
  - Unknown symbols return HTTP 200 JSON with an `"error"` field rather than `isError=true`; the adapter treats these as non-retryable `ProviderClientError`.
- **Retention & Usage Constraint**:
  - **Do not persist or redistribute NSE data** in PostgreSQL or external storage until applicable data-retention and educational/academic usage permissions are explicitly verified.

## 2. GDELT DOC 2.0 API

- **Role**: Primary financial news-discovery provider (`GDELTDocAdapter` using async `httpx`).
- **Endpoint**: `https://api.gdeltproject.org/api/v2/doc/doc` (`GDELT_DOC_API_URL`) with `mode=artlist`, `format=json`.
- **Validated Capabilities**:
  - Company-specific queries returning `url`, `url_mobile`, `title`, `domain`, `language`, `sourcecountry`, `socialimage`, and `seendate`.
  - `seendate` (`YYYYMMDDTHHMMSSZ`) is converted to UTC `published_at_utc` alongside `source_timestamp_raw` and `retrieved_at_utc`.
  - Empty result sets (`{}` or `{"articles": []}`) normalize cleanly to `is_empty=True` with `articles=[]`.
- **Observed Limitations & Rate Limits**:
  - **Three-month rolling window**: Recent article search covers GDELT's documented ~3-month rolling window; historical bulk archive ingestion is out of scope.
  - **250-record cap**: `maxrecords` is capped at `250` per query (small limits such as `3`–`10` are used for validation).
  - **Strict throttling (`429`)**: GDELT enforces **at most 1 request every 5 seconds** and returns HTTP `429` without a `Retry-After` header when exceeded. The adapter enforces `GDELT_MIN_INTERVAL_SECONDS=5.5` and controlled retries with >= 5.5s backoff.
  - **Query syntax errors**: Invalid GDELT syntax (e.g., unparenthesized `OR` clauses) returns HTTP `200` with plain-text error messages; the adapter raises `ProviderResponseError` instead of treating it as empty results.

## 3. Shared Provider Configuration & Resilience

Environment variables in [`.env.example`](../.env.example) / `backend/app/core/config.py`:
- `PROVIDER_TIMEOUT_SECONDS` (default `20.0`), `PROVIDER_MCP_READ_TIMEOUT_SECONDS` (default `30.0`)
- `PROVIDER_MAX_CONCURRENCY` (default `2`), `PROVIDER_MAX_RETRIES` (default `3`), `PROVIDER_RETRY_BASE_DELAY_SECONDS` (default `1.0`)
- `NSE_MCP_MIN_INTERVAL_SECONDS` (default `0.5`), `GDELT_MIN_INTERVAL_SECONDS` (default `5.5`)

## Mandatory Compliance & Usage Rules
1. **No NSE website scraping**: Do not scrape NSE websites directly.
2. **No assumed rights**: Do not assume commercial, redistribution, or model-training rights on NSE market data.
3. **No unauthorized NSE retention**: Do not persist or redistribute NSE data until applicable retention and usage permissions are verified.
4. **FinBERT inference only**: Use FinBERT strictly for inference (e.g., sentiment scoring of news text); do **not** train or fine-tune models on NSE data.
5. **No paid API dependencies**: All data sources and tooling must operate without paid API subscriptions or API keys.
6. **No fabricated data or silent mock fallbacks**: Missing, rate-limited, or errored provider responses must be surfaced explicitly.
7. **Dataset hygiene**: Downloaded datasets must remain outside version control (`.gitignore` excludes `data/`, `datasets/`, `*.csv`, `*.parquet`, `*.sqlite`, `*.db`).
