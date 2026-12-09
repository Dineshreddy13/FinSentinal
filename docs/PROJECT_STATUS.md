# Project Status

## Current Milestone: Milestone 6 — Financial Event Intelligence Engine
- **State**: Complete
- **Scope**: Canonical entity registry & exact/normalized alias resolution (`resolved`, `ambiguous`, `unresolved`), versioned 12-category financial event taxonomy, deterministic baseline event extraction with evidence & confidence/certainty separation, 6 PostgreSQL event intelligence tables (`6a06b925c3e7`), transactional per-item `EventProcessingService` + CLI (`scripts/process_events.py`), mocked unit tests, live PostgreSQL processing verification, and Milestone 5 Alpha Vantage demo provenance correction.

## Milestone 6 Checklist
- [x] Entity registry & conservative resolver (`backend/app/services/entity_resolution.py`) supporting multiple entities per article, sector metadata, and `resolved` / `ambiguous` / `unresolved` states without fuzzy guessing
- [x] Versioned extensible 12-category taxonomy (`backend/app/services/event_taxonomy.py`, `TAXONOMY_VERSION="1.0.0"`)
- [x] Deterministic event extractor (`backend/app/services/event_extraction.py`, `EXTRACTION_VERSION="1.0.0"`) preserving publication timestamps, title/summary evidence, `extraction_confidence` vs. `factual_certainty`, and deterministic `event_fingerprint`
- [x] SQLAlchemy 2.x models & Alembic migration (`6a06b925c3e7_create_financial_event_intelligence_.py`): `entities`, `entity_aliases`, `financial_events`, `event_entities`, `event_evidence`, `news_item_processing_states`
- [x] Repository (`backend/app/db/repositories/events.py`), processing service (`backend/app/services/event_processing.py`), and manual CLI (`backend/scripts/process_events.py`)
- [x] Mocked unit tests (`backend/tests/test_event_intelligence.py`, zero network calls during `pytest`)
- [x] Corrected Alpha Vantage feasibility report & code (`provider_feasibility.py`, `docs/PROVIDER_FEASIBILITY_ALPHA_VANTAGE.md`, `docs/DATA_SOURCES.md`, `docs/DECISIONS.md`) to remove demo-derived BSE/NSE comparison figures and mark live comparison unverified
- [x] Updated `docs/ARCHITECTURE.md`, `docs/DATA_SOURCES.md`, `docs/DECISIONS.md`, and `docs/PROJECT_STATUS.md`

## Milestone 6 Verification Log (2026-12-09)
- `cd backend && uv run alembic upgrade head && uv run alembic check`: exited 0 (`6a06b925c3e7 (head)`, `No new upgrade operations detected.`).
- `cd backend && uv run ruff check . && uv run ruff format --check .`: exited 0 (`58 files already formatted`, zero lint issues).
- `cd backend && uv run pytest`: exited 0 (`54 passed in 12.16s`; mocked tests only, zero network calls).
- Live PostgreSQL processing (`cd backend && uv run python scripts/process_events.py --limit 100`):
  - **Run 1**: seeded `24` entities / `78` seed aliases (`57` distinct normalized aliases); examined `19` persisted `news_items`; `items_processed=16`, `items_no_event=3`, `items_failed=0`, `events_created=24`, `events_merged_evidence=3`, `events_needing_review=12`. DB counts: `entities=24`, `entity_aliases=57`, `financial_events=24`, `event_entities=29`, `event_evidence=27`, `news_item_processing_states=19`.
  - **Run 2**: `items_examined=0` (confirmed incremental & idempotent).

---

## Previous Milestones
- **Milestone 5 — Free Market Data Provider Evaluation (`2026-12-09`)**: Complete (Alpha Vantage evaluated; `ALPHA_VANTAGE_API_KEY` not configured, live BSE/NSE cross-exchange comparison **unverified** after excluding demo data).
- **Milestone 4 — News Persistence & Ingestion (`2026-12-09`)**: Complete (5 PostgreSQL tables, Alembic `05ca187a088d`, idempotent repository/service/CLI, `41 passed`).
- **Milestone 3 — Reliable News Acquisition & Trading Calendar (`2026-12-09`)**: Complete (`NSETradingCalendar`, `GDELTGKGAdapter`, `OfficialRSSAdapter`, `37 passed`).
- **Milestone 2 — Data Quality & Provider Feasibility (`2026-12-09`)**: Complete (6-month OHLCV + corporate actions, quote freshness, GDELT DOC validation, `26 passed`).
- **Milestone 1 — Data Provider Integration (`2026-12-09`)**: Complete (`NSEMarketDataMCPAdapter`, `GDELTDocAdapter`, `19 passed`).
- **Milestone 0 — Project Foundation (`2026-12-09`)**: Complete (PostgreSQL 17 + `pgvector`, FastAPI `/health`, Next.js `16.5.1`).
