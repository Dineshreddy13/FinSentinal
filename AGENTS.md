# AGENTS.md

Persistent instructions for coding agents working in the **FinSentinel** repository.

## Project Scope
FinSentinel is an academic multi-agent financial research and portfolio risk analysis platform focused initially on NIFTY 50 equities.

## Repository Layout
- `backend/`: FastAPI application (Python, Pydantic v2, SQLAlchemy 2.x, Alembic, `uv`, `pytest`, `ruff`).
  - `app/core/`: Settings and core runtime utilities.
  - `app/db/`: SQLAlchemy engine, session management, and declarative base (`alembic/` for migrations).
  - `app/api/`: FastAPI route handlers (transport layer only).
  - `app/services/`: Deterministic business logic and orchestration services (`agents/` for multi-agent orchestration).
  - `app/integrations/`: External data-provider and local Ollama LLM HTTP adapters.
  - `tests/`: `pytest` test suite.
- `frontend/`: Next.js App Router application (TypeScript, Tailwind CSS, `pnpm`).
- `docs/`: Project specification, architecture, data-source constraints, ADRs, and milestone status.
- `docker-compose.yml`: Local infrastructure (PostgreSQL with `pgvector`).

## Architectural Conventions
1. **Domain-oriented modular structure**: Keep API routes, business logic, database access, and external provider integrations separate.
2. **Deterministic financial math**: Financial calculations must remain deterministic and independent of LLMs.
3. **Replaceable provider adapters**: Access external data sources (market data, news, etc.) only through well-defined adapter interfaces.
4. **Timestamps**: Store all timestamps in UTC and preserve original source timestamps alongside ingestion timestamps.
5. **No fabricated data**: Never fabricate financial data or silently fall back to mock data on provider/DB failure.
6. **Minimalism**: Keep files focused and reasonably small; avoid unnecessary abstractions, dependencies, and empty modules.
7. **Documentation sync**: Update relevant files in `docs/` (including `docs/DECISIONS.md` and `docs/PROJECT_STATUS.md`) whenever architecture or decisions change.
8. **Local-only inference & non-advice boundaries**: FinBERT, RAG embeddings, and Ollama multi-agent orchestration run strictly locally using pinned revisions or already-installed models (no auto-pulling, no paid inference APIs). Agents are invoked strictly through an allowlisted registry without recursion, and assistant responses must never generate personalized buy/sell instructions.

## Data-Source Rules
- **No scraping / no unauthorized retention**: Do not scrape NSE websites or assume commercial, redistribution, or model-training rights on NSE data.
- **FinBERT**: Intended for inference only; do not train models on NSE market data.
- **Zero paid APIs**: Do not introduce paid third-party API dependencies.
- See `docs/DATA_SOURCES.md` for full provider constraints.

## Verification & Quality Gates
- **Backend**:
  - Manage dependencies with `uv` (`cd backend && uv sync`).
  - Lint and format with Ruff (`uv run ruff check .`, `uv run ruff format --check .`).
  - Run tests with pytest (`uv run pytest`).
- **Frontend**:
  - Manage dependencies with `pnpm` (`cd frontend && pnpm install`).
  - Lint, type-check, and build (`pnpm lint`, `pnpm build`).
- **Secrets & Data**: Never commit `.env` files, credentials, API keys, or downloaded datasets.
