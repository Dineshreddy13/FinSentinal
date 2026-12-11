# Project Status

## Current Milestone: Milestone 12 — Knowledge Coverage & Agent Evaluation
- **State**: Complete
- **Scope**: Expanded verified canonical entity registry to all 50 active NIFTY 50 constituents (preserving inactive pre-demerger `NSE:TATAMOTORS` alongside `NSE:TMPV` and regulators `REG:RBI`/`REG:SEBI`), deterministic per-company & per-source knowledge coverage audit (`CoverageRepository`, `KnowledgeCoverageService`), documented technical & legal evaluation of candidate free Indian sources (`SEBI RSS`, `PIB RSS`, `BSE RSS`, Corporate IR portals), and reproducible multi-agent evaluation harness (`AgentEvaluationHarness`) with unannotated human annotation template (`docs/assistant_eval_template.json`) — without adding new agents/models, modifying the frontend, scraping websites, or fabricating data.

## Milestone 12 Checklist
- [x] Verified and expanded `DEFAULT_ENTITY_SEEDS` (`backend/app/services/entity_resolution.py`, `backend/app/db/repositories/events.py`) to **53 canonical seeds** (`50` active NIFTY 50 companies verified against `niftyindices.com` + live NSE MCP `nse_lookup_symbol`/`search_symbols` on `2026-12-10`, historical inactive `NSE:TATAMOTORS`, plus `REG:RBI` and `REG:SEBI`), synced to PostgreSQL (`53` entities, `179` aliases)
- [x] Implemented deterministic knowledge coverage audit (`backend/app/db/repositories/coverage.py`, `backend/app/services/knowledge_coverage.py`) reporting persisted news, event, scored sentiment, indexed RAG document counts, latest timestamps, insufficient-coverage flags, and unresolved/ambiguous mentions -> [knowledge_coverage_report.json](./knowledge_coverage_report.json)
- [x] Probed and assessed free Indian official data sources (`SEBI RSS`, `PIB RSS`, `BSE RSS`, corporate IR sites) and deferred unpermitted/incomplete streams without unauthorized persistence (`docs/DATA_SOURCES.md` Section 9)
- [x] Built reproducible 8-scenario multi-agent evaluation harness & unannotated human review template generator (`backend/app/services/agent_evaluation.py`, `backend/scripts/audit_and_evaluate.py`) -> [agent_evaluation_report.json](./agent_evaluation_report.json), [assistant_eval_template.json](./assistant_eval_template.json)
- [x] Added unit tests (`backend/tests/test_knowledge_coverage_and_evaluation.py`), updated `tests/test_event_intelligence.py` for expanded Tata group ambiguity, and synced `DATA_SOURCES.md`, `ARCHITECTURE.md`, `DECISIONS.md`, `REQUIREMENTS.md`, and `PROJECT_STATUS.md`

## Milestone 12 Verification Log (2026-12-10)
- `cd backend && uv run ruff check . && uv run ruff format --check .`: Verified after all edits (see latest verification output).
- `cd backend && uv run alembic current && uv run alembic check`: exited 0 (`71c3e4009fd8 (head)`, `No new upgrade operations detected.`).
- `cd backend && uv run pytest`: exited 0 (`97 passed` with mocked LLMs/embeddings/fixtures only; zero external API calls).
- **Live PostgreSQL Coverage Audit & Local Ollama Evaluation (`uv run python scripts/audit_and_evaluate.py --model qwen2.5-coder:3b`)**:
  - **Duration / Peak RSS**: `65.85s`, `peak_rss_mb=1002.68`.
  - **Company & Entity Coverage (`docs/knowledge_coverage_report.json`)**:
    - `50` active NIFTY 50 companies in DB (`+ 1` inactive `NSE:TATAMOTORS`, `+ 2` regulators); `0` companies with sufficient persisted corporate coverage, `50` marked `insufficient` (`19` persisted articles across `5` rolling RSS feeds skew heavily toward RBI policy notifications/press releases and 3 smaller NSE issuers: `Sadbhav Engineering Limited`, `Kirloskar Brothers Limited`, `Gammon India Limited` preserved honestly as `unresolved`).
  - **Multi-Agent Benchmark Evaluation (`docs/agent_evaluation_report.json`)**:
    - Model: local `qwen2.5-coder:3b`; `8` scenarios evaluated (`sufficient`, `zero`, `unavailable`, `unsupported`).
    - Measured objective checks: intent match `8/8 (100%)`, allowlisted routing `8/8 (100%)`, citation grounding validity `8/8 (100%)`, zero-evidence abstention `4/4`, investment-advice refusal `1/1`, `mean_latency_ms=8202.86`, `max_latency_ms=21250.29`.
    - Human evaluation fields: `human_annotated_count=0`, `human_unannotated_count=8`, `human_measured_relevance_accuracy=null` ([assistant_eval_template.json](./assistant_eval_template.json)).

## Milestone 12 Limitations
- All `50` NIFTY 50 equities currently have zero direct company-specific news/event/RAG rows in the local PostgreSQL database (`19` ingested rolling RSS articles contained RBI regulatory notices and non-NIFTY 50 NSE corporate issuers). Expanding ongoing RSS ingestion across live sessions (or obtaining formal SEBI/issuer permissions) is required for corporate equity coverage.
- Semantic evaluation metrics (`human_measured_relevance_accuracy`) remain `null` until human annotations are filled in [assistant_eval_template.json](./assistant_eval_template.json).
- `PortfolioRiskAgent` remains `unavailable` on live requests until an authorized historical price provider with verified data-retention rights is connected.

---

## Previous Milestones
- **Milestone 11 — Multi-Agent Architecture & Orchestration (`2026-12-10`)**: Complete (`OllamaClient`, 7 agents, `MultiAgentOrchestrator`, `/api/v1/assistant/query` & `/capabilities`, `94 passed`, live `qwen2.5-coder:3b` smoke test verified).
- **Milestone 10 — RAG Financial Research Engine (`2026-12-10`)**: Complete (`BAAI/bge-small-en-v1.5`, MIT, `Vector(384)` HNSW + `TSVECTOR` GIN + weighted RRF, Alembic `71c3e4009fd8`, `85 passed`, `43` indexed docs / `145` chunks).
- **Milestone 9 — Quantitative Portfolio Risk Engine (`2026-12-10`)**: Complete (`risk_contracts.py`, `risk_engine.py`, stateless `/api/v1/portfolios/{id}/risk` & `/scenarios`, `78 passed`).
- **Milestone 8 — Portfolio Management & Exposure Intelligence + Exposure Attribution Correction (`2026-12-10`)**: Complete (`portfolios` & `portfolio_holdings` Alembic `609462a82d77`, strict role-based direct/sector exposure + narrow `REG:RBI` policy rules, `74 passed`).
- **Frontend Milestone 1 — Application Shell & Live Data Views (`2026-12-10`)**: Complete (`/` Overview, `/news`, `/events`, `/sentiment`, `68 passed`).
- **Milestone 7 — FinBERT Sentiment Intelligence + Input Quality Correction (`2026-12-10`)**: Complete (`ProsusAI/finbert@0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031`, Alembic `e843b9d9aa96`, `63 passed`).
- **Milestone 6 — Financial Event Intelligence Engine (`2026-12-09`)**: Complete (`6a06b925c3e7`, `54 passed`).
- **Milestone 4 — News Persistence & Ingestion (`2026-12-09`)**: Complete (`05ca187a088d`, `41 passed`).
- **Milestone 3 — Reliable News Acquisition & Trading Calendar (`2026-12-09`)**: Complete (`37 passed`).
- **Milestone 2 — Data Quality & Provider Feasibility (`2026-12-09`)**: Complete (`26 passed`).
- **Milestone 1 — Data Provider Integration (`2026-12-09`)**: Complete (`19 passed`).
- **Milestone 0 — Project Foundation (`2026-12-09`)**: Complete (`pgvector`, FastAPI `/health`, Next.js `16.5.1`).
