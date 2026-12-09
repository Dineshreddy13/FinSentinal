# Requirements

## Technology Stack
- **Frontend**: Next.js (App Router), TypeScript, Tailwind CSS, managed with `pnpm`.
- **Backend**: FastAPI, Python, Pydantic v2, managed with `uv`.
- **Database**: PostgreSQL with the `pgvector` extension.
- **ORM & Migrations**: SQLAlchemy 2.x and Alembic.
- **Infrastructure**: Docker Compose (local PostgreSQL service with health check).
- **Backend Quality**: `pytest` for automated tests and `ruff` for linting/formatting.

## Non-Functional & Architectural Requirements
1. **Modular, domain-oriented structure**: Separate API routes, business logic, database access, and external provider integrations.
2. **Deterministic calculations**: All financial calculations must be deterministic and independent of LLMs.
3. **Replaceable provider adapters**: External data providers must be accessed behind adapter boundaries.
4. **Timestamp integrity**: Store timestamps in UTC; preserve original source timestamps.
5. **No fabricated data**: Never fabricate financial data or silently fall back to mock data.
6. **Security & hygiene**: Environment-based configuration via `.env` (`.env.example` committed); never commit secrets or downloaded datasets.

## Milestone 0 Scope (Foundation Only)
Included in Milestone 0:
- Repository structure, `AGENTS.md`, and core `docs/` files.
- Docker Compose configuration for PostgreSQL + `pgvector` with a health check.
- FastAPI backend with environment configuration, SQLAlchemy 2.x + Alembic wiring, and a `/health` endpoint verifying application and database connectivity.
- Next.js App Router frontend with TypeScript, Tailwind CSS, and a minimal landing page.
- Basic backend tests (`pytest`), Ruff checks, and verified frontend build.

Explicitly out of scope for Milestone 0:
- Financial agents or multi-agent orchestration.
- FinBERT integration.
- RAG or vector embeddings pipelines.
- Market-data ingestion.
- Portfolio calculations or optimization.
- Authentication.
- PDF report generation.
- Redis, Kafka, or additional infrastructure.
