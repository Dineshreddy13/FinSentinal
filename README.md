<<<<<<< HEAD
# FinSentinal
=======
# FinSentinel

Academic multi-agent financial research and deterministic portfolio risk analysis platform focused initially on NIFTY 50 equities.

See [docs/INDEX.md](./docs/INDEX.md) for architecture, requirements, data-source constraints, ADRs, and milestone status.

## Prerequisites

- **Docker & Docker Compose** (for PostgreSQL 17 + `pgvector`)
- **Python 3.12+** and **[uv](https://docs.astral.sh/uv/)**
- **Node.js 20+** and **[pnpm](https://pnpm.io/)**

## Quick Setup

### 1. Environment Configuration
Copy the example environment file and adjust values if needed:

```bash
cp .env.example .env
```

### 2. Start PostgreSQL (`pgvector`)
Ensure the Docker daemon is running (`sudo systemctl start docker` on systemd hosts), then start the database container:

```bash
docker compose up -d postgres
docker compose ps
```

The `postgres` service uses `pgvector/pgvector:pg17`, enables the `vector` extension via `docker/postgres/init.sql`, and defines a `pg_isready` health check.

### 3. Backend Setup & Run
```bash
cd backend
uv sync
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Health endpoint:
```bash
curl -i http://localhost:8000/health
```
- Returns `200 OK` with `"status": "ok"` and `"pgvector_enabled": true` when PostgreSQL with `pgvector` is reachable.
- Returns `503 Service Unavailable` with `"status": "degraded"` when PostgreSQL is unreachable (no silent mock fallback).

### 4. Frontend Setup & Run
```bash
cd frontend
pnpm install
pnpm dev
```

Open [http://localhost:3000](http://localhost:3000).

## Verification Commands

### Backend
```bash
cd backend
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run alembic heads
```

### Frontend
```bash
cd frontend
pnpm lint
pnpm typecheck
pnpm build
```

### Docker Compose Configuration
```bash
docker compose config --quiet
```

## Milestone 0 Verification Summary

| Check | Outcome | Notes |
| --- | --- | --- |
| `docker compose config --quiet` | Passed | Validated `docker-compose.yml` syntax. |
| `docker compose up -d postgres` | Passed | Container `finsentinel-postgres` (`pgvector/pgvector:pg17`) reported `healthy`. |
| `uv sync` (`backend/`) | Passed | Installed 36 packages (`FastAPI 0.166.0`, `SQLAlchemy 2.1.10`, `Alembic 1.20.1`, `Pydantic 2.14.4`, `pytest 9.2.0`, `ruff 0.17.6`). |
| `uv run ruff check .` & `format --check .` | Passed | All 14 backend Python files clean. |
| `uv run pytest` | Passed | 2/2 health endpoint tests passed (`200` healthy stub, `503` unavailable stub). |
| `uv run alembic current` | Passed | Connected cleanly via `PostgresqlImpl` to live PostgreSQL. |
| `uv run uvicorn app.main:app` + `GET /health` | Passed (200) | Returned `200 OK` with `"status": "ok"`, `"database": "connected"`, `"pgvector_enabled": true` (and `503` when DB offline). |
| `pnpm lint`, `pnpm typecheck`, `pnpm build` | Passed | `Next.js 16.5.1` (Turbopack), ESLint, `tsc --noEmit`, and production build succeeded. |
>>>>>>> ec4e4ea (feat: initialize frontend with Tailwind CSS and create foundational components)
