# Project Status

## Current Milestone: Milestone 1 — Data Provider Integration
- **State**: Complete
- **Scope**: Async external data-provider integrations under `backend/app/integrations/` for NSE Market Data MCP (Bhavcopy + CM Market via Streamable HTTP) and GDELT DOC 2.0 API, typed Pydantic v2 models, shared throttling/concurrency/retry controls, mocked unit tests, live smoke-test script, and updated documentation.

## Milestone 1 Checklist
- [x] Shared async resilience & timestamp normalization (`backend/app/integrations/common.py`)
- [x] Provider configuration in `backend/app/core/config.py` and `.env.example`
- [x] `NSEMarketDataMCPAdapter` (`market_data/`) using official `mcp` Python SDK (`2.3.0`) over Streamable HTTP
- [x] `GDELTDocAdapter` (`news/`) using async `httpx` with conservative 5.5s throttling and 429/`Retry-After` handling
- [x] Mocked unit tests (`19 passed` total, zero external network calls during `pytest`)
- [x] Manual live connectivity smoke-test script (`backend/scripts/smoke_providers.py`) executed against live endpoints
- [x] Updated `docs/DATA_SOURCES.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, and `docs/PROJECT_STATUS.md`

## Milestone 1 Verification Log (2026-12-09)
- `cd backend && uv run ruff check . && uv run ruff format --check .`: exited 0 (`28 files already formatted`, zero lint issues).
- `cd backend && uv run pytest`: exited 0 (`19 passed in 0.75s` across `test_health.py`, `test_integrations_common.py`, `test_nse_mcp_adapter.py`, `test_gdelt_adapter.py`).
- `cd backend && uv run python scripts/smoke_providers.py` (manual live validation):
  - `bhavcopy` MCP (`https://mcp.nseindia.in/bhavcopy/cm/mcp`): 25 tools discovered; retrieved 21 trading days of OHLCV for `RELIANCE` (`last_close=1324.9`) and `INFY` (`last_close=1252.8`).
  - `cmmkt` MCP (`https://mcp.nseindia.in/cmmkt/mcp`): 18 tools discovered; retrieved latest quotes for `RELIANCE` and `INFY` with `source_ts_raw='2026-12-09 16:00:28'` normalized to `2026-12-09T10:30:28+00:00`.
  - GDELT DOC 2.0 (`https://api.gdeltproject.org/api/v2/doc/doc`): `'Infosys'` (`max_records=3`) returned 3 articles with UTC `published_at_utc`, URLs, domains, and `source_country`; empty query `'FinSentinelNonExistentTicker998877'` returned `is_empty=True` (`0` articles).

---

## Previous Milestone: Milestone 0 — Project Foundation
- **State**: Complete (`2026-12-09`)
- Docker Compose PostgreSQL 17 (`pgvector/pgvector:pg17`) healthy, FastAPI `/health` verified (`200 OK` with DB connected; `503` when unavailable), and Next.js `16.5.1` frontend linted, type-checked, and built.
