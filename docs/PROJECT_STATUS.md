# Project Status

## Current Milestone: Frontend Milestone 1 — Application Shell & Live Data Views
- **State**: Complete (browser DevTools live Chrome visual inspection unverified due to `DevToolsActivePort` not enabled on host; SSR, API, error-state, build, and responsive layout classes verified)
- **Scope**: Read-only FastAPI endpoints (`/api/v1/dashboard/summary`, `/api/v1/news`, `/api/v1/news/{id}`, `/api/v1/events`, `/api/v1/events/{id}`, `/api/v1/sentiment/summary`, `/api/v1/sentiment`), SQLAlchemy 2.x read repository (`backend/app/db/repositories/read_views.py`) + service (`backend/app/services/read_queries.py`), clean light-theme Next.js App Router research shell (`Overview /`, `News Explorer /news` + `/news/[id]`, `Financial Events /events` + `/events/[id]`, `Sentiment Analytics /sentiment`), server-only `BACKEND_API_URL` with `force-dynamic` / `no-store`, IST (`Asia/Kolkata`) timestamps, explicit skipped-sentiment separation (`null` never coerced to `neutral`), mocked FastAPI read API tests (`test_read_api.py`), and end-to-end live PostgreSQL + Next.js SSR checks.

## Frontend Milestone 1 Checklist
- [x] Read-only FastAPI routers (`backend/app/api/dashboard.py`, `news.py`, `events.py`, `sentiment.py`), Pydantic v2 response models (`backend/app/api/schemas.py`), bounded pagination (`page_size <= 50`), filters, UTC timestamps, and `SQLAlchemyError` -> HTTP `503` guard
- [x] Separation of concerns via `ResearchReadRepository` (`backend/app/db/repositories/read_views.py`) and `ResearchQueryService` (`backend/app/services/read_queries.py`) with batch `IN` hydration and zero raw ORM exposure
- [x] Responsive light-theme application shell (`frontend/src/components/shell/AppShell.tsx`, `SidebarNav.tsx`, `frontend/src/app/globals.css`) and reusable components (`PageHeader`, `MetricCard`, `Badge`, `DistributionBar`, `FilterBar`, `PaginationControls`, `EmptyState`, `ErrorState`, `PageLoadingSkeleton`)
- [x] Live Server Component pages (`force-dynamic` + `cache: "no-store"` via server-only `BACKEND_API_URL`) for **Overview** (`/`), **News Explorer** (`/news`, `/news/[id]`), **Financial Events** (`/events`, `/events/[id]`), and **Sentiment Analytics** (`/sentiment`) with IST timestamp formatting (`Asia/Kolkata`)
- [x] Strict data-integrity controls: skipped segments displayed distinctly (`Skipped — No Prediction`, never `neutral`), explicit `Model Predictions vs. Measured Accuracy` boundary (`Unmeasured`), zero hardcoded metrics or mock fallbacks
- [x] Backend read API unit tests (`backend/tests/test_read_api.py`) and updated `README.md`, `docs/ARCHITECTURE.md`, and `docs/PROJECT_STATUS.md`

## Frontend Milestone 1 Verification Log (2026-12-10)
- `cd backend && uv run ruff check . && uv run ruff format --check .`: exited 0 (`74 files already formatted`, zero lint issues).
- `cd backend && uv run pytest`: exited 0 (`68 passed in 12.32s`; mocked unit tests only).
- `cd frontend && pnpm lint && pnpm typecheck && pnpm build`: exited 0 (ESLint clean, TypeScript `tsc --noEmit` clean, Next.js `16.5.1` production build succeeded with dynamic routes `/`, `/events`, `/events/[id]`, `/news`, `/news/[id]`, `/sentiment`).
- Live PostgreSQL + FastAPI + Next.js production verification:
  - Backend endpoints (`/health`, `/api/v1/dashboard/summary`, `/api/v1/news?page=1&page_size=5`, `/api/v1/news/1`, `/api/v1/events?page=1&page_size=5`, `/api/v1/events/1`, `/api/v1/sentiment/summary`, `/api/v1/sentiment?page=1&page_size=20`) all returned `HTTP 200` against PostgreSQL; `/api/v1/news/999999` returned `HTTP 404`.
  - Next.js SSR pages (`/`, `/news`, `/news/1`, `/events`, `/events/1`, `/sentiment`) all returned `HTTP 200` with `Backend Healthy` and `IST` timestamps rendered and zero `NaN%` / `Application error` strings.
  - Unavailable-backend Error State check (`BACKEND_API_URL=http://127.0.0.1:59999` on `/`, `/news`, `/events`, `/sentiment`) returned `HTTP 200` rendering `Service Unavailable` cleanly with no fake fallback metrics.
  - Live Chrome DevTools browser session failed to connect (`Could not find DevToolsActivePort` at `/home/burnknuckle/.config/google-chrome/DevToolsActivePort`), leaving interactive desktop/mobile browser screenshot inspection unverified on host Chrome.

---

## Previous Milestones
- **Milestone 7 — FinBERT Sentiment Intelligence + Input Quality Correction (`2026-12-10`)**: Complete (`ProsusAI/finbert@0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031`, lazy CPU-default inference, generic RSS title filtering `1.1.0`, append-only PostgreSQL persistence, Alembic `e843b9d9aa96`, `63 passed`).
  - Manual smoke test (`1.1.0`, offline CPU): `19` items, `segments_scored=57`, `segments_skipped=9` (`company_name_only_title`), `segments_failed=0`, `duration_seconds=14.473s`, `peak_rss_mb=1768.63`; `66` historical `1.0.0` rows preserved alongside `66` `1.1.0` rows; unannotated `57`-record template in [sentiment_eval_template.json](./sentiment_eval_template.json).
- **Milestone 6 — Financial Event Intelligence Engine (`2026-12-09`)**: Complete (12-category event taxonomy, conservative entity resolution, 6 PostgreSQL tables, Alembic `6a06b925c3e7`, `54 passed`).
- **Milestone 4 — News Persistence & Ingestion (`2026-12-09`)**: Complete (5 PostgreSQL tables, Alembic `05ca187a088d`, idempotent repository/service/CLI, `41 passed`).
- **Milestone 3 — Reliable News Acquisition & Trading Calendar (`2026-12-09`)**: Complete (`NSETradingCalendar`, `GDELTGKGAdapter`, `OfficialRSSAdapter`, `37 passed`).
- **Milestone 2 — Data Quality & Provider Feasibility (`2026-12-09`)**: Complete (6-month OHLCV + corporate actions, quote freshness, GDELT DOC validation, `26 passed`).
- **Milestone 1 — Data Provider Integration (`2026-12-09`)**: Complete (`NSEMarketDataMCPAdapter`, `GDELTDocAdapter`, `19 passed`).
- **Milestone 0 — Project Foundation (`2026-12-09`)**: Complete (PostgreSQL 17 + `pgvector`, FastAPI `/health`, Next.js `16.5.1`).
