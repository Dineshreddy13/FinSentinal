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

## Implemented Domain Capabilities (Through Milestone 8)
- **News & Disclosure Persistence (Milestone 4)**: Idempotent ingestion and UTC tracking for GDELT 2.0 GKG and official NSE/RBI RSS feeds.
- **Financial Event Intelligence (Milestone 6)**: Conservative exact/normalized alias resolution (`resolved` / `ambiguous` / `unresolved`), 12-category extensible event taxonomy, evidence linking, and SHA-256 `event_fingerprint` deduplication.
- **Local FinBERT Sentiment & Input Screening (Milestone 7 + Input Quality Correction)**: Offline-capable CPU/CUDA local inference (`ProsusAI/finbert`), sentence-aware chunking, deterministic skipping of company-name-only / boilerplate RSS titles without neutral coercion, append-only versioned persistence, and unannotated evaluation templates.
- **Research Web Shell & Live Views (Frontend Milestone 1)**: Light-theme Next.js SSR workspace (`Overview`, `News Explorer`, `Financial Events`, `Sentiment Analytics`) backed by typed `/api/v1` FastAPI endpoints with IST (`Asia/Kolkata`) formatting.
- **Portfolio Management & Exposure Intelligence (Milestone 8)**:
  - Multi-portfolio creation, atomic holding allocation management (`allocation_pct > 0`, unique company per portfolio, sum `100.00% ± 0.01%`), and deletion without market-price requirements or authentication.
  - Deterministic direct exposure ($E = \sum w_h$ strictly for explicitly affected companies), narrowly validated sector-level exposure, and explicit unresolved/ambiguous relationship reporting with traceable rationale, supporting evidence, and no predicted loss or optimization claims.
- **Quantitative Portfolio Risk & Scenario Engine (Milestone 9)**:
  - Provider-independent validated price-series contracts (`AuthorizedPriceSeries`, rejecting mixed exchanges/currencies/frequencies/adjustment bases and invalid observations) and replaceable `AuthorizedHistoricalPriceProvider` interface without persisting market prices or making unnecessary provider calls.
  - Deterministic calculation of simple/log returns, weighted portfolio returns, frequency-aware annualized return/volatility ($252$/$52$/$12$), sample covariance & correlation ($ddof=1$), Sharpe ratio, maximum drawdown, historical VaR/CVaR, and explicit user-shock scenario estimates over fixed portfolio allocations (no optimization, RL, LLMs, or loss forecasting from event exposures).
- **Local RAG Financial Research Engine (Milestone 10)**:
  - Evidence-grounded hybrid retrieval combining local `BAAI/bge-small-en-v1.5` dense embeddings stored in PostgreSQL `pgvector` (`Vector(384)`, HNSW cosine index) and persisted `TSVECTOR` full-text search ranked via Reciprocal Rank Fusion (`RRF`), indexing persisted news, derived financial events, and caller-supplied authorized documents with SHA-256 deduplication and no web scraping or LLM generation.
- **Multi-Agent Architecture & Orchestration (Milestone 11)**:
  - Central allowlisted multi-agent orchestrator coordinating local Ollama structured intent classification, hybrid RAG research, persisted event intelligence, persisted FinBERT sentiment readouts (excluding skipped segments), deterministic portfolio exposure, unavailable-aware portfolio risk, and evidence-validated response synthesis over `POST /api/v1/assistant/query` and `GET /api/v1/assistant/capabilities` without automated trades, recursive agents, or personalized investment advice.
- **Knowledge Coverage & Agent Evaluation (Milestone 12)**:
  - Complete verified canonical registry of all 50 active NIFTY 50 constituents (plus historical pre-demerger `NSE:TATAMOTORS` preserved inactive and `REG:RBI`/`REG:SEBI`), deterministic per-company coverage audit (`knowledge_coverage.py`), free official source due-diligence (`DATA_SOURCES.md` Section 9), and reproducible multi-agent evaluation harness (`agent_evaluation.py`) paired with an unannotated human-review template (`assistant_eval_template.json`).
