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

### 3. Backend Setup, Migrations & Run
```bash
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Health and read-only research API endpoints (`/api/v1`):
```bash
curl -i http://localhost:8000/health
curl -s http://localhost:8000/api/v1/dashboard/summary
curl -s "http://localhost:8000/api/v1/news?page=1&page_size=20"
curl -s "http://localhost:8000/api/v1/events?page=1&page_size=20"
curl -s "http://localhost:8000/api/v1/sentiment/summary"
```
- `/health` returns `200 OK` with `"status": "ok"` and `"pgvector_enabled": true` when PostgreSQL with `pgvector` is reachable.
- All endpoints return `503 Service Unavailable` when PostgreSQL is unreachable (no silent mock fallback).

### 4. Manual News Ingestion CLI
Ingest GDELT 2.0 GKG and official NSE/RBI RSS feeds into PostgreSQL (no background scheduler):

```bash
cd backend
uv run python scripts/ingest_news.py --source all --gkg-limit 50 --rss-limit 10
# Or RSS only:
uv run python scripts/ingest_news.py --source rss --rss-limit 10
```

### 5. Frontend Setup & Run
The Next.js Server Components read `BACKEND_API_URL` server-side (defaulting to `http://localhost:8000`, never exposed to browser clients):

```bash
cd frontend
cp .env.example .env.local  # optional if overriding BACKEND_API_URL
pnpm install
pnpm dev
```

Open [http://localhost:3000](http://localhost:3000) for **Overview** (`/`), **News Explorer** (`/news`), **Financial Events** (`/events`), and **Sentiment Analytics** (`/sentiment`). All displayed timestamps use Asia/Kolkata (`IST`).

## Verification Commands

### Backend
```bash
cd backend
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run alembic current
uv run alembic check
```

### Manual Provider Smoke & Validation Scripts
```bash
cd backend
uv run python scripts/smoke_providers.py
uv run python scripts/validate_providers.py
uv run python scripts/smoke_milestone3.py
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
