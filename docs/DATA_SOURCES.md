# Data Sources & Compliance Constraints

This document records the external data sources integrated in FinSentinel, observed capabilities and limitations from Milestone 1 and Milestone 2 feasibility checks, configuration settings, and mandatory compliance boundaries.

## 1. NSE Market Data MCP (Streamable HTTP)

- **Role**: Primary market-data provider for NIFTY 50 equities (`NSEMarketDataMCPAdapter` via official Python `mcp` SDK `2.3.0` using Streamable HTTP).
- **Configured Endpoints**:
  - **Bhavcopy MCP**: `https://mcp.nseindia.in/bhavcopy/cm/mcp` (`NSE_MCP_BHAVCOPY_URL`) — **25 tools discovered**.
  - **CM Market MCP**: `https://mcp.nseindia.in/cmmkt/mcp` (`NSE_MCP_CMMKT_URL`) — **18 tools discovered**.
- **Validated Tools & Capabilities (Milestones 1 & 2)**:
  - `get_stock_history` (Bhavcopy): Fetches daily OHLCV bars (`symbol`, `months`, `endDate`). Verified live over **6 months** (`2026-06-08` to `2026-12-09`) for `RELIANCE`, `TCS`, and `INFY` by chaining two 3-month chunks via `next_end_date` (127 bars each, zero duplicates, zero OHLC/volume violations, strictly chronological).
  - `get_corporate_actions` (Bhavcopy): Returns splits, bonus issues, dividends, and `adjustmentFactor` (plus optional `warning`). Verified live for `RELIANCE` (including historical `2024-10-28` `Bonus 1:1`, `adjustmentFactor=0.5`), `TCS`, and `INFY`.
  - `cm_get_stock_quote` (CM Market): Fetches latest quote (`symbol`) with `lastTradedPrice`, OHLC, 52-week range, `updatedAt` (UTC), and `latestTimestamp` (NSE `Asia/Kolkata` IST).
- **Observed Limitations & Timestamp Semantics**:
  - **3-month per-call cap**: `get_stock_history` returns at most 3 months per request (`next_end_date` required for longer horizons).
  - **Unadjusted historical prices**: Bhavcopy OHLCV bars are raw unadjusted prices (`unadjusted_prices=True`). Any multi-period return, volatility, or drawdown calculation **must** apply split/bonus adjustments using `get_corporate_actions` (`adjustmentFactor`) and cross-check any `warning` flag.
  - **Exchange holidays vs. weekends**: Across `2026-06-08` to `2026-12-09`, all three NIFTY 50 stocks shared 6 missing weekdays (`2026-06-26`, `2026-09-14`, `2026-10-02`, `2026-10-20`, `2026-11-10`, `2026-11-24`). Weekday absences must not be assumed equivalent to weekends and should be distinguished as exchange holidays vs. symbol-specific gaps.
  - **Quote freshness outside market hours**: Outside `09:15–15:30 IST` Mon–Fri, `cm_get_stock_quote` continues returning the last published session timestamp (e.g., `2026-12-09 16:00:28 IST` -> `2026-12-09T10:30:28Z`), so freshness checks must distinguish closed-market staleness from intraday staleness.
  - **Error payloads**: Unknown symbols return HTTP `200` JSON containing `"error"` rather than `isError=true`; the adapter maps these to non-retryable `ProviderClientError`.
- **Unresolved Retention & Usage Permissions**:
  - **Do not persist or redistribute NSE data** in PostgreSQL or external storage until NSE MCP / NSE India retention, redistribution, academic/educational licensing, and commercial boundaries are explicitly verified and documented.

## 2. GDELT DOC 2.0 API

- **Role**: Primary financial news-discovery provider (`GDELTDocAdapter` using async `httpx`).
- **Endpoint**: `https://api.gdeltproject.org/api/v2/doc/doc` (`GDELT_DOC_API_URL`) with `mode=artlist`, `format=json`.
- **Validated Capabilities**:
  - Company-specific queries returning `url`, `url_mobile`, `title`, `domain`, `language`, `sourcecountry`, `socialimage`, and `seendate`.
  - `seendate` (`YYYYMMDDTHHMMSSZ`) converts to UTC `published_at_utc` alongside `source_timestamp_raw` and `retrieved_at_utc`.
  - Empty result sets (`{}` or `{"articles": []}`) normalize cleanly to `is_empty=True` with `articles=[]`.
  - Canonical URL normalization strips scheme/host casing, `www.`, default ports, `#fragment`, trailing slashes, and tracking parameters (`utm_*`, `fbclid`, `gclid`, `mc_cid`, `mc_eid`, `ref`) for duplicate detection.
- **Observed Limitations & Rate Limits**:
  - **Three-month rolling window**: Recent article search covers GDELT's documented ~3-month rolling window; historical bulk archive ingestion is out of scope.
  - **250-record cap**: `maxrecords` is capped at `250` per query.
  - **Strict / intermittent IP-level `429` throttling**: GDELT enforces at most **1 request every 5 seconds** (`Please limit requests to one every 5 seconds...`) and does **not** send a `Retry-After` header. During Milestone 2 live validation (`2026-12-09T16:33Z`), both GDELT queries exhausted retries under HTTP `429` (`overall_status="degraded"`), whereas earlier Milestone 1 smoke testing succeeded after backoff; pipelines must tolerate intermittent GDELT rate-limit unavailability without failing NSE checks or fabricating articles.
  - **Query syntax errors**: Invalid GDELT syntax (e.g., unparenthesized `OR` clauses) returns HTTP `200` with plain-text error messages; the adapter raises `ProviderResponseError`.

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
7. **Dataset hygiene**: Downloaded datasets and raw provider responses must never be exposed in validation reports or committed to version control (`.gitignore` excludes `data/`, `datasets/`, `*.csv`, `*.parquet`, `*.sqlite`, `*.db`).
