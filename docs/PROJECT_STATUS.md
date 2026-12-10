# Project Status

## Current Milestone: Milestone 9 — Quantitative Portfolio Risk Engine
- **State**: Complete
- **Scope**: Deterministic, provider-independent quantitative portfolio risk and scenario analysis (`risk_contracts.py`, `risk_engine.py`, `AuthorizedHistoricalPriceProvider`), strict input contracts rejecting mixed exchanges/currencies/frequencies/adjustment bases and invalid observations, frequency-aware return/volatility/covariance/correlation/Sharpe/drawdown/VaR/CVaR metrics over fixed portfolio allocations, stateless `/api/v1/portfolios/{id}/risk` and `/scenarios` endpoints without market-price persistence or external API calls, and synthetic unit tests (`test_quantitative_risk_engine.py`).

## Milestone 9 Checklist
- [x] Validated historical price-series data contracts (`backend/app/services/risk_contracts.py`: `AuthorizedPriceSeries`, `PriceObservation`, `DataFrequency`, `AdjustmentBasis`) and replaceable `AuthorizedHistoricalPriceProvider` protocol (`backend/app/integrations/market_data/base.py`) rejecting mixed exchanges, mixed/conflicting currencies, incompatible frequencies, mixed adjustment bases, duplicate/unsorted dates, and non-positive/non-finite closes
- [x] Deterministic return & risk calculations (`backend/app/services/risk_engine.py`): simple/log returns, strict date-intersection alignment, weighted portfolio returns, frequency-aware geometric annualized returns (`252`/`52`/`12`), annualized volatility, $ddof=1$ period & annualized covariance matrices, correlation matrix with `null` handling on zero-variance assets, configurable Sharpe ratio (`RISK_FREE_RATE_ANNUAL=0.06` / explicit parameter), maximum drawdown (`peak`/`trough`/`recovery` dates), and empirical left-tail historical VaR & CVaR (`RISK_VAR_CONFIDENCE_LEVEL=0.95`)
- [x] Hypothetical scenario evaluator (`evaluate_hypothetical_scenario`): fixed-weight estimated portfolio return under explicit asset shocks, tracking shocked/unshocked weights, unknown keys, and explicit non-loss boundary assumptions
- [x] Portfolio integration without weight modification or optimization (`PortfolioRiskService` + stateless `POST /api/v1/portfolios/{id}/risk` and `POST /api/v1/portfolios/{id}/scenarios` in `backend/app/api/portfolios.py`, configurable via `backend/app/core/config.py` / `.env.example`)
- [x] Comprehensive synthetic unit tests (`backend/tests/test_quantitative_risk_engine.py`) clearly marked synthetic (never reported as live market performance) and updated `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/REQUIREMENTS.md`, and `docs/PROJECT_STATUS.md`

## Milestone 9 Verification Log (2026-12-10)
- `cd backend && uv run ruff check . && uv run ruff format --check .`: exited 0 (`83 files already formatted`, zero lint issues).
- `cd backend && uv run alembic current && uv run alembic check`: exited 0 (`609462a82d77 (head)`, `No new upgrade operations detected.`).
- `cd backend && uv run pytest`: exited 0 (`78 passed in 13.93s`; mocked & clearly synthetic unit tests only, zero external API calls, zero market-data persistence).
- `cd frontend && pnpm lint && pnpm typecheck && pnpm build`: unchanged cleanly from Milestone 8 (frontend unmodified per Milestone 9 restrictions).

## Milestone 9 Limitations
- Currently verified on synthetic test fixtures only; live authorized historical adjusted-price series are not connected or persisted until NSE/vendor retention and educational/commercial licensing permissions are resolved.
- Historical empirical VaR/CVaR and sample covariance/correlation assume stationarity and require adequate sample depth (runs with `< 20` aligned return observations emit explicit small-sample uncertainty warnings; `< 2` returns fail with `RiskInsufficientDataError`).

---

## Previous Milestones
- **Milestone 8 — Portfolio Management & Exposure Intelligence + Exposure Attribution Correction (`2026-12-10`)**: Complete (`portfolios` & `portfolio_holdings` Alembic `609462a82d77`, strict role-based direct/sector exposure + narrow `REG:RBI` policy rules, `74 passed`, live PostgreSQL portfolio CRUD & SSR verified; host Chrome `DevToolsActivePort` visual inspection unverified).
- **Frontend Milestone 1 — Application Shell & Live Data Views (`2026-12-10`)**: Complete (read-only `/api/v1` endpoints, light-theme Next.js App Router views for `/`, `/news`, `/events`, `/sentiment`, `68 passed`).
- **Milestone 7 — FinBERT Sentiment Intelligence + Input Quality Correction (`2026-12-10`)**: Complete (`ProsusAI/finbert@0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031`, lazy CPU-default inference, generic RSS title filtering `1.1.0`, append-only PostgreSQL persistence, Alembic `e843b9d9aa96`, `63 passed`).
  - Manual smoke test (`1.1.0`, offline CPU): `19` items, `segments_scored=57`, `segments_skipped=9` (`company_name_only_title`), `segments_failed=0`, `duration_seconds=14.473s`, `peak_rss_mb=1768.63`; `66` historical `1.0.0` rows preserved alongside `66` `1.1.0` rows; unannotated `57`-record template in [sentiment_eval_template.json](./sentiment_eval_template.json).
- **Milestone 6 — Financial Event Intelligence Engine (`2026-12-09`)**: Complete (12-category event taxonomy, conservative entity resolution, 6 PostgreSQL tables, Alembic `6a06b925c3e7`, `54 passed`).
- **Milestone 4 — News Persistence & Ingestion (`2026-12-09`)**: Complete (5 PostgreSQL tables, Alembic `05ca187a088d`, idempotent repository/service/CLI, `41 passed`).
- **Milestone 3 — Reliable News Acquisition & Trading Calendar (`2026-12-09`)**: Complete (`NSETradingCalendar`, `GDELTGKGAdapter`, `OfficialRSSAdapter`, `37 passed`).
- **Milestone 2 — Data Quality & Provider Feasibility (`2026-12-09`)**: Complete (6-month OHLCV + corporate actions, quote freshness, GDELT DOC validation, `26 passed`).
- **Milestone 1 — Data Provider Integration (`2026-12-09`)**: Complete (`NSEMarketDataMCPAdapter`, `GDELTDocAdapter`, `19 passed`).
- **Milestone 0 — Project Foundation (`2026-12-09`)**: Complete (PostgreSQL 17 + `pgvector`, FastAPI `/health`, Next.js `16.5.1`).
