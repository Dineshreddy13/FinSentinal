# Project Status

## Current Milestone: Milestone 10 — RAG Financial Research Engine
- **State**: Complete
- **Scope**: Local evidence-grounded RAG retrieval engine indexing persisted `news_items`, deduplicated `financial_events` + `event_evidence`, and caller-supplied authorized documents into PostgreSQL `pgvector` (`Vector(384)` HNSW cosine index) and persisted `TSVECTOR` (GIN index), hybrid RRF ranking (`rag_retrieval.py`), typed `/api/v1/rag/*` API routes (`status`, `ingest`, `retrieve`, `documents/{document_id}`), and manual CLI (`backend/scripts/ingest_rag.py`) — without LLM generation, multi-agent orchestration, scraping, or paid APIs.

## Milestone 10 Checklist
- [x] `pgvector` Python integration (`pgvector==0.5.1`) and PostgreSQL schema/migration (`backend/alembic/versions/71c3e4009fd8_create_rag_pgvector_tables.py` creating `rag_documents`, `rag_document_entities`, and `rag_document_chunks` with `Vector(384)` HNSW `vector_cosine_ops` + generated stored `TSVECTOR` GIN index; PostgreSQL 17 `vector 1.0.0` extension enabled)
- [x] Pinned lightweight local embedding model (`BAAI/bge-small-en-v1.5`, MIT license, immutable SHA `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, `384` dims, CLS pooling + L2 norm) in `backend/app/services/rag_embeddings.py` with lazy loading outside startup/`/health` and strict dimension/finiteness/zero-norm validation
- [x] Deterministic text normalization, boundary-aware overlapping chunking (`RAG_CHUNK_SIZE_CHARS=900`, `RAG_CHUNK_OVERLAP_CHARS=150`), SHA-256 `content_hash`/`chunk_hash` deduplication, idempotent ingestion, version-aware chunk replacement, and savepoint failure isolation (`rag_processing.py`, `rag_ingestion.py`, `db/repositories/rag.py`)
- [x] Hybrid semantic (`pgvector` cosine distance `<=>`) + lexical (PostgreSQL `ts_rank_cd` over disjunctive `to_tsquery`) retrieval combined via weighted Reciprocal Rank Fusion (`rrf_k=60`) with `company`, `event_category`, `source_key`, `source_kind`, and `date_from`/`date_to` filters plus explicit non-factual `boundary_note` (`rag_retrieval.py`)
- [x] Typed `/api/v1/rag/status`, `/api/v1/rag/ingest`, `/api/v1/rag/retrieve`, and `/api/v1/rag/documents/{document_id}` endpoints (`app/api/rag.py`, `schemas_rag.py`), CLI tool (`scripts/ingest_rag.py`), mocked unit suite (`tests/test_rag_research_engine.py`), and updated `ARCHITECTURE.md`, `DATA_SOURCES.md`, `DECISIONS.md`, and `PROJECT_STATUS.md`

## Milestone 10 Verification Log (2026-12-10)
- `cd backend && uv run ruff check . && uv run ruff format --check .`: exited 0 (`93 files already formatted`, zero lint issues).
- `cd backend && uv run alembic current && uv run alembic check`: exited 0 (`71c3e4009fd8 (head)`, `No new upgrade operations detected.`).
- `cd backend && uv run pytest`: exited 0 (`85 passed`; mocked embeddings & synthetic fixtures only, zero external network calls or weight downloads).
- **Live local `BAAI/bge-small-en-v1.5` CPU smoke tests against PostgreSQL 17 (`vector 1.0.0`)**:
  - Initial ingestion (`uv run python scripts/ingest_rag.py --limit 100`): processed `43` persisted candidates (`19` `news_items` + `24` `financial_events`), `indexed_documents=43`, `chunks_written=145`, `failed_documents=0`, `duration_seconds=54.8691` (includes initial 133 MB Hugging Face Hub weight download), `peak_rss_mb=1219.08`.
  - Offline idempotency & hybrid query (`uv run python scripts/ingest_rag.py --offline --limit 100 --query "RBI regulatory directions banking credit" --top-k 4`): `unchanged_skipped=43`, `chunks_written=0`, ingestion check `duration_seconds=0.17`, `peak_rss_mb=981.54`; hybrid RRF returned `4` passages matching both `semantic_pgvector` and `lexical_fts` (`financial_event:11` Section 35A Banking Regulation Act directions #1 with `semantic_score=0.783233`, `lexical_score=0.565217`, `combined_score=0.03252247`; `financial_event:24` Non-resident Investment in Debt Instruments #4 with `semantic_score=0.780853`, `lexical_score=0.52381`, `combined_score=0.03033088`).
  - Live FastAPI `TestClient(app)` check against PostgreSQL: `GET /api/v1/rag/status` returned `200` (`total_documents=43`, `total_chunks=145`, `model_loaded=false`); `POST /api/v1/rag/retrieve` (`"SEBI regulatory compliance circular"`, `source_kind="financial_event"`) returned `200` (`result_count=3`, top hit `financial_event:18`, `canonical_url=https://rbi.org.in/scripts/NotificationUser.aspx?Id=13779&Mode=0`); `GET /api/v1/rag/documents/34` returned `200` (`financial_event:18`, `1` chunk).

## Milestone 10 Limitations
- Live corpus currently contains the 19 persisted `news_items` and 24 derived `financial_events` in PostgreSQL (mostly RBI/NSE disclosures); corporate equity coverage expands as more news/events or authorized filings are ingested.
- Chunking is character-bounded (`900` chars / `150` overlap) using whitespace token counts rather than exact subword tokenizer boundaries (`max_length=512`), relying on Transformers truncation for unusually dense single paragraphs.
- Hybrid retrieval ranks passages without LLM answer generation; similarity and RRF scores do not establish factual certainty or financial impact.

---

## Previous Milestones
- **Milestone 9 — Quantitative Portfolio Risk Engine (`2026-12-10`)**: Complete (`risk_contracts.py`, `risk_engine.py`, stateless `/api/v1/portfolios/{id}/risk` & `/scenarios`, `78 passed`).
- **Milestone 8 — Portfolio Management & Exposure Intelligence + Exposure Attribution Correction (`2026-12-10`)**: Complete (`portfolios` & `portfolio_holdings` Alembic `609462a82d77`, strict role-based direct/sector exposure + narrow `REG:RBI` policy rules, `74 passed`, live PostgreSQL portfolio CRUD & SSR verified; host Chrome `DevToolsActivePort` visual inspection unverified).
- **Frontend Milestone 1 — Application Shell & Live Data Views (`2026-12-10`)**: Complete (read-only `/api/v1` endpoints, light-theme Next.js App Router views for `/`, `/news`, `/events`, `/sentiment`, `68 passed`).
- **Milestone 7 — FinBERT Sentiment Intelligence + Input Quality Correction (`2026-12-10`)**: Complete (`ProsusAI/finbert@0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031`, lazy CPU-default inference, generic RSS title filtering `1.1.0`, append-only PostgreSQL persistence, Alembic `e843b9d9aa96`, `63 passed`).
- **Milestone 6 — Financial Event Intelligence Engine (`2026-12-09`)**: Complete (12-category event taxonomy, conservative entity resolution, 6 PostgreSQL tables, Alembic `6a06b925c3e7`, `54 passed`).
- **Milestone 4 — News Persistence & Ingestion (`2026-12-09`)**: Complete (5 PostgreSQL tables, Alembic `05ca187a088d`, idempotent repository/service/CLI, `41 passed`).
- **Milestone 3 — Reliable News Acquisition & Trading Calendar (`2026-12-09`)**: Complete (`NSETradingCalendar`, `GDELTGKGAdapter`, `OfficialRSSAdapter`, `37 passed`).
- **Milestone 2 — Data Quality & Provider Feasibility (`2026-12-09`)**: Complete (6-month OHLCV + corporate actions, quote freshness, GDELT DOC validation, `26 passed`).
- **Milestone 1 — Data Provider Integration (`2026-12-09`)**: Complete (`NSEMarketDataMCPAdapter`, `GDELTDocAdapter`, `19 passed`).
- **Milestone 0 — Project Foundation (`2026-12-09`)**: Complete (PostgreSQL 17 + `pgvector`, FastAPI `/health`, Next.js `16.5.1`).
