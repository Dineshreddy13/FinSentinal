# Architecture

## High-Level System Overview

```text
+-----------------------+        HTTP/JSON        +------------------------+
|   Next.js Frontend    | ----------------------> |    FastAPI Backend     |
| (App Router, TS, TW)  |                         | (Pydantic, Services)   |
+-----------------------+                         +-----------+------------+
                                                              |
                      +---------------------------------------+---------------------------------------+
                      | SQLAlchemy 2.x / psycopg                                                      | Async Adapters
                      v                                                                               v
          +------------------------+                                                  +--------------------------------+
          | PostgreSQL + pgvector  |                                                  | External Provider Integrations |
          |   (Docker Compose)     |                                                  |  - NSE Market Data MCP (HTTP)  |
          +------------------------+                                                  |  - GDELT DOC 2.0 API (HTTPS)   |
                                                                                      +--------------------------------+
```

## Layering & Separation of Concerns

The backend follows a strict domain-oriented modular layout so responsibilities stay decoupled:

1. **API Layer (`backend/app/api/`)**:
   - FastAPI routers (`assistant.py`, `health.py`, `dashboard.py`, `news.py`, `events.py`, `portfolios.py`, `rag.py`, `sentiment.py`), typed Pydantic v2 schemas (`schemas.py`, `schemas_portfolio.py`, `schemas_rag.py`), bounded pagination, filtering, stateless quantitative risk/scenario compute routes, hybrid RAG knowledge ingestion/retrieval endpoints (`/api/v1/rag/*`), allowlisted multi-agent orchestration endpoints (`/api/v1/assistant/*`), and HTTP `404`/`409`/`422`/`503` status mapping.
   - Contains no direct SQL queries or business logic.
2. **Service / Business Logic Layer (`backend/app/services/`)**:
   - Deterministic business workflows, read-query DTO hydration (`read_queries.py`), portfolio exposure analysis (`portfolio_exposure.py`), quantitative portfolio risk & scenario calculations (`risk_contracts.py`, `risk_engine.py`), local evidence-grounded RAG indexing & hybrid RRF retrieval (`rag_embeddings.py`, `rag_processing.py`, `rag_ingestion.py`, `rag_retrieval.py`), and multi-agent orchestration (`agents/contracts.py`, `agents/specialists.py`, `agents/orchestrator.py`).
   - Financial calculations, event matching, and evidence validation remain strictly deterministic; LLM responsibilities are restricted cleanly to structured intent classification and grounded response synthesis.
3. **Database & Repository Layer (`backend/app/db/` & `backend/alembic/`)**:
   - SQLAlchemy 2.x engine, session lifecycle, declarative base, ORM models (`news_sources`, `news_items`, `news_item_entities`, `ingestion_runs`, `ingestion_checkpoints`, `entities`, `entity_aliases`, `financial_events`, `event_entities`, `event_evidence`, `news_item_processing_states`, `news_item_sentiments`, `sentiment_processing_states`, `portfolios`, `portfolio_holdings`, `rag_documents`, `rag_document_entities`, `rag_document_chunks`), PostgreSQL repositories (`repositories/`), and Alembic migrations.
   - Note: NSE market-price persistence remains intentionally excluded until NSE usage permissions are verified.
4. **Core Configuration (`backend/app/core/`)**:
   - Pydantic-settings configuration loaded from environment variables.
5. **External Provider Integrations (`backend/app/integrations/`)**:
   - `common.py`: Shared async rate limiting (`AsyncRateLimiter`), bounded concurrency (`asyncio.Semaphore`), controlled retries (`run_with_retries`) respecting HTTP `429` / `Retry-After` while never retrying permanent `4xx` / `ProviderClientError` failures, and UTC timestamp parsers.
   - `market_data/`: Replaceable `MarketDataProvider` protocol, Pydantic v2 models (`HistoricalOHLCVSeries`, `MarketQuote`, `MCPServerTools`), and `NSEMarketDataMCPAdapter` using the official `mcp` Python SDK over Streamable HTTP.
   - `news/`: Replaceable `NewsProvider` protocol, shared `NewsArticle` / `GKGTone` / `RSSFeedResult` models, URL canonicalization and `stable_id` deduplication (`dedup.py`), incremental `GDELTGKGAdapter` (`lastupdate.txt` + MD5 verification), `OfficialRSSAdapter` (NSE & RBI feeds), and optional `GDELTDocAdapter`.
   - `backend/app/services/trading_calendar.py`: Official 2026 NSE equity holiday and special trading session calendar distinguishing scheduled closures from missing trading sessions.
   - `backend/app/services/entity_resolution.py`, `event_taxonomy.py`, `event_extraction.py`, `event_processing.py`: Deterministic financial event intelligence engine resolving entities conservatively (`resolved`/`ambiguous`/`unresolved`), classifying news across 12 extensible categories, deduplicating events via `event_fingerprint`, and tracking per-item processing state/version (`news_item_processing_states`).
   - `backend/app/services/sentiment.py`, `sentiment_processing.py`, `sentiment_evaluation.py`: Local `ProsusAI/finbert` (immutable commit SHA `0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031`) sentiment analysis with lazy model loading, sentence-aware chunking, generic company-only/non-descriptive RSS title filtering (`skipped_non_informative`), independent headline vs. summary scoring without neutral fallback on skipped inputs, append-only PostgreSQL persistence (`news_item_sentiments`, `sentiment_processing_states`), and deterministic human-annotation evaluation metrics.

## Repository Structure

```text
FinSentinal/
├── AGENTS.md
├── README.md
├── .env.example
├── .gitignore
├── docker-compose.yml
├── docker/
│   └── postgres/
│       └── init.sql
├── docs/
│   ├── INDEX.md
│   ├── PROJECT_OVERVIEW.md
│   ├── REQUIREMENTS.md
│   ├── ARCHITECTURE.md
│   ├── DATA_SOURCES.md
│   ├── DECISIONS.md
│   ├── PROJECT_STATUS.md
│   ├── agent_evaluation_report.json
│   ├── assistant_eval_template.json
│   ├── knowledge_coverage_report.json
│   └── sentiment_eval_template.json
├── backend/
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   ├── script.py.mako
│   │   └── versions/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py
│   │   ├── core/
│   │   │   └── config.py
│   │   ├── db/
│   │   │   ├── base.py
│   │   │   ├── models.py
│   │   │   ├── session.py
│   │   │   └── repositories/
│   │   │       ├── __init__.py
│   │   │       ├── assistant.py
│   │   │       ├── coverage.py
│   │   │       ├── events.py
│   │   │       ├── news.py
│   │   │       ├── portfolios.py
│   │   │       ├── rag.py
│   │   │       ├── read_views.py
│   │   │       └── sentiment.py
│   │   ├── api/
│   │   │   ├── assistant.py
│   │   │   ├── dashboard.py
│   │   │   ├── events.py
│   │   │   ├── health.py
│   │   │   ├── news.py
│   │   │   ├── portfolios.py
│   │   │   ├── rag.py
│   │   │   ├── schemas.py
│   │   │   ├── schemas_portfolio.py
│   │   │   ├── schemas_rag.py
│   │   │   └── sentiment.py
│   │   ├── services/
│   │   │   ├── agents/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── contracts.py
│   │   │   │   ├── orchestrator.py
│   │   │   │   └── specialists.py
│   │   │   ├── agent_evaluation.py
│   │   │   ├── data_quality.py
│   │   │   ├── entity_resolution.py
│   │   │   ├── event_extraction.py
│   │   │   ├── event_processing.py
│   │   │   ├── event_taxonomy.py
│   │   │   ├── health.py
│   │   │   ├── knowledge_coverage.py
│   │   │   ├── news_ingestion.py
│   │   │   ├── portfolio_exposure.py
│   │   │   ├── provider_feasibility.py
│   │   │   ├── rag_embeddings.py
│   │   │   ├── rag_ingestion.py
│   │   │   ├── rag_processing.py
│   │   │   ├── rag_retrieval.py
│   │   │   ├── read_queries.py
│   │   │   ├── risk_contracts.py
│   │   │   ├── risk_engine.py
│   │   │   ├── sentiment.py
│   │   │   ├── sentiment_evaluation.py
│   │   │   ├── sentiment_processing.py
│   │   │   └── trading_calendar.py
│   │   └── integrations/
│   │       ├── __init__.py
│   │       ├── common.py
│   │       ├── llm/
│   │       │   ├── __init__.py
│   │       │   └── ollama.py
│   │       ├── market_data/
│   │       │   ├── __init__.py
│   │       │   ├── alpha_vantage.py
│   │       │   ├── base.py
│   │       │   ├── models.py
│   │       │   └── nse_mcp.py
│   │       └── news/
│   │           ├── __init__.py
│   │           ├── base.py
│   │           ├── dedup.py
│   │           ├── gdelt.py
│   │           ├── gdelt_gkg.py
│   │           ├── models.py
│   │           └── rss.py
│   ├── scripts/
│   │   ├── audit_and_evaluate.py
│   │   ├── evaluate_alphavantage.py
│   │   ├── export_sentiment_eval_template.py
│   │   ├── ingest_news.py
│   │   ├── ingest_rag.py
│   │   ├── process_events.py
│   │   ├── process_sentiment.py
│   │   ├── smoke_assistant.py
│   │   ├── smoke_milestone3.py
│   │   ├── smoke_providers.py
│   │   └── validate_providers.py
│   └── tests/
│       ├── test_alpha_vantage_and_feasibility.py
│       ├── test_data_quality.py
│       ├── test_event_intelligence.py
│       ├── test_finbert_sentiment.py
│       ├── test_gdelt_adapter.py
│       ├── test_gdelt_gkg_adapter.py
│       ├── test_health.py
│       ├── test_integrations_common.py
│       ├── test_knowledge_coverage_and_evaluation.py
│       ├── test_multi_agent_orchestration.py
│       ├── test_news_persistence_and_ingestion.py
│       ├── test_nse_mcp_adapter.py
│       ├── test_portfolios_and_exposure.py
│       ├── test_quantitative_risk_engine.py
│       ├── test_rag_research_engine.py
│       ├── test_read_api.py
│       ├── test_rss_and_dedup.py
│       └── test_trading_calendar.py
└── frontend/
    ├── .env.example
    ├── package.json
    ├── pnpm-lock.yaml
    ├── tsconfig.json
    ├── next.config.ts
    ├── postcss.config.mjs
    ├── eslint.config.mjs
    └── src/
        ├── app/
        │   ├── error.tsx
        │   ├── globals.css
        │   ├── layout.tsx
        │   ├── loading.tsx
        │   ├── page.tsx
        │   ├── events/
        │   │   ├── loading.tsx
        │   │   ├── page.tsx
        │   │   └── [id]/
        │   │       └── page.tsx
        │   ├── news/
        │   │   ├── loading.tsx
        │   │   ├── page.tsx
        │   │   └── [id]/
        │   │       └── page.tsx
        │   ├── portfolios/
        │   │   ├── actions.ts
        │   │   ├── loading.tsx
        │   │   ├── page.tsx
        │   │   ├── new/
        │   │   │   └── page.tsx
        │   │   └── [id]/
        │   │       ├── loading.tsx
        │   │       ├── page.tsx
        │   │       └── edit/
        │   │           └── page.tsx
        │   └── sentiment/
        │       ├── loading.tsx
        │       └── page.tsx
        ├── components/
        │   ├── portfolios/
        │   │   ├── AllocationBar.tsx
        │   │   ├── DeletePortfolioButton.tsx
        │   │   └── PortfolioBuilderForm.tsx
        │   ├── shell/
        │   │   ├── AppShell.tsx
        │   │   └── SidebarNav.tsx
        │   └── ui/
        │       ├── Badge.tsx
        │       ├── DistributionBar.tsx
        │       ├── FilterControls.tsx
        │       ├── MetricCard.tsx
        │       ├── PageHeader.tsx
        │       ├── PaginationControls.tsx
        │       └── StatePanels.tsx
        └── lib/
            ├── api.ts
            ├── format.ts
            └── types.ts
```

## Timestamp & Data Integrity Policy
- **UTC storage & normalization**: All persisted and normalized timestamps use timezone-aware UTC (`datetime.timezone.utc`); NSE IST timestamps (`Asia/Kolkata`) and GDELT `seendate` values are normalized to UTC.
- **Source timestamps**: External records preserve their original provider/publication timestamp (`source_timestamp_raw`, `source_timestamp_utc` / `published_at_utc`) alongside `retrieved_at_utc`.
- **No silent fallbacks**: If PostgreSQL or an upstream provider is unavailable, rate-limited, or returns malformed payloads, explicit errors are raised rather than fabricating data.
