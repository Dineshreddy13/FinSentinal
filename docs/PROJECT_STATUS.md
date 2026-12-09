# Project Status

## Current Milestone: Milestone 4 — News Persistence & Ingestion
- **State**: Complete
- **Scope**: SQLAlchemy 2.x PostgreSQL persistence models (`news_sources`, `news_items`, `news_item_entities`, `ingestion_runs`, `ingestion_checkpoints`), Alembic migration (`05ca187a088d`), idempotent PostgreSQL repository upserts, `NewsIngestionService` + manual CLI (`scripts/ingest_news.py`), bounded single-manifest-refresh on GKG HTTP 404, calendar separation of special Muhurat trading sessions from missing regular weekday sessions, mocked unit tests, and live PostgreSQL verification.

## Milestone 4 Checklist
- [x] SQLAlchemy 2.x models (`backend/app/db/models.py`) and Alembic migration (`05ca187a088d_create_news_persistence_tables.py`) applied cleanly to PostgreSQL
- [x] PostgreSQL repository (`backend/app/db/repositories/news.py`) with batch upserts, `COALESCE` preservation of existing non-null fields, `first_seen_at_utc` preservation, and `news_item_entities` deduplication
- [x] `NewsIngestionService` (`backend/app/services/news_ingestion.py`) & manual CLI (`backend/scripts/ingest_news.py`) coordinating GKG and NSE/RBI RSS without schedulers or brokers
- [x] GDELT GKG single bounded manifest refresh on HTTP 404 + `ingestion_delay_seconds` tracking
- [x] Trading calendar updated so `2026-11-08` Muhurat Trading is tracked in `missing_special_sessions` rather than `missing_trading_sessions`
- [x] Mocked unit tests (`41 passed`, zero external network calls during `pytest`)
- [x] Live PostgreSQL ingestion verified across repeated runs (idempotent deduplication confirmed)
- [x] Updated `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, and `docs/PROJECT_STATUS.md`

## Milestone 4 Verification Log (2026-12-09)
- `cd backend && uv run alembic upgrade head && uv run alembic check`: exited 0 (`05ca187a088d (head)`, `No new upgrade operations detected.`).
- `cd backend && uv run ruff check . && uv run ruff format --check .`: exited 0 (`46 files already formatted`, zero lint issues).
- `cd backend && uv run pytest`: exited 0 (`41 passed in 11.99s`; mocked tests only, zero network calls).
- Live PostgreSQL CLI ingestion (`cd backend && uv run python scripts/ingest_news.py`):
  - **Run 1 (`--source all --gkg-limit 25 --rss-limit 5`)**: 4 RSS feeds succeeded (`18` items inserted across `nse_corporate_announcements`, `nse_financial_results`, `rbi_press_releases`, `rbi_notifications`); `gdelt_gkg_v2` failed explicitly (`ProviderClientError: HTTP 404`) after 1 bounded manifest refresh and recorded failure in `ingestion_runs` / `ingestion_checkpoints`. DB counts: `news_sources=5`, `news_items=18`, `ingestion_runs=5`, `ingestion_checkpoints=5`.
  - **Run 2 (`--source all --gkg-limit 25 --rss-limit 5`)**: `1` newly published NSE announcement inserted, `17` previously ingested RSS items skipped via incremental checkpoints (`news_items=19`).
  - **Run 3 (`--source rss --rss-limit 5`)**: `18` fetched, `0` inserted, `0` updated, `18` skipped (`news_items` remained `19`, confirming zero duplicate creation on repeated ingestion).

---

## Previous Milestones
- **Milestone 3 — Reliable News Acquisition & Trading Calendar (`2026-12-09`)**: Complete (`NSETradingCalendar`, `GDELTGKGAdapter`, `OfficialRSSAdapter`, `deduplicate_articles`, `37 passed`).
- **Milestone 2 — Data Quality & Provider Feasibility (`2026-12-09`)**: Complete (6-month OHLCV + corporate actions, quote freshness, GDELT DOC validation, `26 passed`).
- **Milestone 1 — Data Provider Integration (`2026-12-09`)**: Complete (`NSEMarketDataMCPAdapter`, `GDELTDocAdapter`, `19 passed`).
- **Milestone 0 — Project Foundation (`2026-12-09`)**: Complete (PostgreSQL 17 + `pgvector`, FastAPI `/health`, Next.js `16.5.1`).
