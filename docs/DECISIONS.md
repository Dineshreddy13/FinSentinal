# Architecture Decision Records (ADRs)

## ADR-001: Modular Monolith with Layer Separation
- **Status**: Accepted
- **Context**: Milestone 0 establishes the foundation for an academic platform combining web UI, REST APIs, database persistence, and future deterministic risk math + provider adapters.
- **Decision**: Structure the backend as a modular FastAPI application separating `api/` (HTTP), `services/` (business logic), and `db/` (SQLAlchemy 2.x + Alembic), paired with a Next.js App Router frontend. Avoid premature microservices, message brokers (Redis/Kafka), or empty placeholder modules.
- **Consequences**: Fast local iteration, low operational overhead, and clear boundaries for adding domain modules in later milestones.

## ADR-002: PostgreSQL with `pgvector` via Docker Compose
- **Status**: Accepted
- **Context**: The platform requires relational storage for structured entities/time series and future vector similarity support without adding separate vector-database infrastructure.
- **Decision**: Standardize on PostgreSQL 17 with the `pgvector` extension (`pgvector/pgvector:pg17`) orchestrated via `docker-compose.yml` with a `pg_isready` health check. Use `psycopg` (v3) with SQLAlchemy 2.x and Alembic.
- **Consequences**: Single database engine for relational and vector workloads; straightforward local reproducibility.

## ADR-003: Tooling & Package Management (`uv` and `pnpm`)
- **Status**: Accepted
- **Context**: Reproducible dependency resolution and fast linting/testing are essential across Python and TypeScript stacks.
- **Decision**: Use `uv` with `pyproject.toml`/`uv.lock` for Python (`FastAPI`, `Pydantic v2`, `SQLAlchemy 2.x`, `Alembic`, `pytest`, `ruff`) and `pnpm` for the Next.js (`App Router`, `TypeScript`, `Tailwind CSS`) frontend.
- **Consequences**: Deterministic lockfiles and unified developer commands.

## ADR-004: Explicit Health Check Semantics
- **Status**: Accepted
- **Context**: Both Docker Compose and application monitoring need reliable visibility into API and database readiness without hiding failures.
- **Decision**: Expose `GET /health` in FastAPI returning application metadata and live database connectivity status (`SELECT 1`), returning HTTP `503` if PostgreSQL is unreachable rather than masking the error.
- **Consequences**: Clear operational readiness signal aligned with the no-silent-fallback rule.

## ADR-005: Replaceable Async Provider Adapters with Shared Resilience
- **Status**: Accepted
- **Context**: Milestone 1 integrates NSE Market Data MCP (Bhavcopy and CM Market via Streamable HTTP) and GDELT DOC 2.0 API without persisting NSE data prematurely or leaking provider specifics into services/routes.
- **Decision**: Define `MarketDataProvider` and `NewsProvider` `Protocol` interfaces under `backend/app/integrations/`, implement `NSEMarketDataMCPAdapter` (using official Python `mcp` SDK) and `GDELTDocAdapter` (using async `httpx`), and centralize `AsyncRateLimiter`, bounded concurrency (`asyncio.Semaphore`), and `RetryPolicy` in `common.py` (honoring HTTP `429`/`Retry-After` while never retrying permanent `4xx`/`ProviderClientError` errors).
- **Consequences**: Providers can be swapped or mocked cleanly in tests without external network calls, and upstream rate limits or errors surface explicitly without fabricated fallback data.

## ADR-006: Ephemeral NSE Validation Without Persistence Until Permissions Verified
- **Status**: Accepted
- **Context**: Milestone 2 validates 6-month historical OHLCV, corporate actions, latest quotes, and GDELT news quality across NIFTY 50 symbols. NSE Bhavcopy historical prices are unadjusted (`SPLIT`/`BONUS` ex-dates require adjustment), and NSE MCP data-retention, redistribution, and commercial/model-training permissions remain unverified.
- **Decision**: Implement deterministic validation and aggregated feasibility reporting (`backend/app/services/data_quality.py`) strictly in memory without creating database tables, migrations, or persisting raw NSE payloads. Reports emit only aggregated counts, coverage dates, freshness metrics, and failure diagnostics.
- **Consequences**: Zero unauthorized persistence or exposure of raw NSE data; persistence schema design remains gated on explicit verification of NSE usage terms.
