# Project Status

## Current Milestone: Milestone 7 — FinBERT Sentiment Intelligence (+ Input Quality Correction)
- **State**: Complete
- **Scope**: Local CPU-default (CUDA-capable) inference with `ProsusAI/finbert` pinned to immutable revision `0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031` (`CC BY-NC-SA 4.0`), lazy loading outside FastAPI startup and `/health`, offline `local_files_only` support, sentence-aware chunking without silent truncation, deterministic screening for generic company-only / non-descriptive RSS titles (`skipped_non_informative`, `inference_version="1.1.0"`), independent headline vs. summary scoring without neutral fallback on skipped segments, append-only PostgreSQL persistence (`news_item_sentiments`, `sentiment_processing_states`, Alembic `e843b9d9aa96`), batch processing service + CLI (`scripts/process_sentiment.py`) distinguishing processed/skipped/failed segments, unannotated human-evaluation template export + evaluation metrics, and mocked unit tests.

## Milestone 7 Checklist
- [x] `ProsusAI/finbert` integrated locally via `transformers==5.27.0` + `torch==2.15.0+cu132`, pinned to immutable SHA `0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031`, with `id2label` validation, CPU default (`finbert_device="cpu"`), CUDA opt-in, lazy loading, offline cache support, and `CC BY-NC-SA 4.0` documentation
- [x] Sentiment analysis service (`backend/app/services/sentiment.py`): three-class probabilities, predicted label, `model_confidence` (separated from factual certainty/financial impact), sentence-aware token-bounded chunking (`<=510` content tokens), SHA-256 `input_hash`, deterministic preprocessing, explicit empty/non-English skipping, and deterministic input quality screening (`assess_segment_informativeness`) skipping company-name-only/generic RSS titles independently from summaries without defaulting skipped sentiment to `neutral`
- [x] Append-only SQLAlchemy 2.x models & Alembic migration (`e843b9d9aa96_create_finbert_sentiment_tables.py`): `news_item_sentiments` (`uq_news_item_sentiments_versioned_segment` preserving `1.0.0` outputs when `1.1.0` runs) and `sentiment_processing_states`
- [x] Incremental repository (`backend/app/db/repositories/sentiment.py`), batch processing service (`backend/app/services/sentiment_processing.py` tracking `segments_scored`, `segments_skipped`, `segments_failed`, and `skip_reasons`), and manual CLI (`backend/scripts/process_sentiment.py`)
- [x] Evaluation template exporter & deterministic metrics (`backend/app/services/sentiment_evaluation.py`, `backend/scripts/export_sentiment_eval_template.py`, `docs/sentiment_eval_template.json`) keeping `human_sentiment_label: null`, filtering to scored segments, and tracking `skipped_or_missing_predictions` separately from `neutral`
- [x] Mocked unit tests (`backend/tests/test_finbert_sentiment.py`, zero downloads/network calls during `pytest`) covering generic titles, empty summaries, meaningful headlines, skipped segments without neutral fallback, failure counts, and append-only preservation
- [x] Updated `docs/ARCHITECTURE.md`, `docs/DATA_SOURCES.md`, `docs/DECISIONS.md`, `docs/INDEX.md`, and `docs/PROJECT_STATUS.md`

## Milestone 7 Verification Log (2026-12-10)
- `cd backend && uv run alembic current && uv run alembic check`: exited 0 (`e843b9d9aa96 (head)`, `No new upgrade operations detected.`).
- `cd backend && uv run ruff check . && uv run ruff format --check .`: exited 0 (`66 files already formatted`, zero lint issues).
- `cd backend && uv run pytest`: exited 0 (`63 passed in 12.17s`; mocked tests only, zero downloads or network calls).
- Manual local-model CPU smoke test against PostgreSQL (`ProsusAI/finbert@0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031`):
  - **Initial Baseline (`1.0.0`, cold weight download + inference)**: examined `19` items, `segments_scored=66`, `segments_inserted=66`, `duration_seconds=93.741s`, `peak_rss_mb=1872.7`.
  - **Input-Filtered Run (`1.1.0`, offline CPU inference via `process_sentiment.py --offline --limit 100`)**: examined `19` items, `items_processed=19`, `items_failed=0`, `segments_scored=57` (`10` informative RBI headlines + `47` summary chunks across all `19` items), `segments_skipped=9` (`skip_reasons={"company_name_only_title": 9}`), `segments_failed=0`, `segments_inserted=66`, `duration_seconds=14.473s`, `peak_rss_mb=1768.63`.
  - **Follow-up Idempotency Check (`1.1.0`, offline no-op)**: `items_examined=0`, `duration_seconds=0.027s`, `peak_rss_mb=88.7` (lazy load skipped PyTorch/FinBERT).
  - **Append-only DB Verification**: confirmed all `66` historical `1.0.0` rows remained intact alongside all `66` new `1.1.0` rows (`9` skipped headlines carry `status='skipped_non_informative'`, `skip_reason='company_name_only_title'`, and `predicted_label=NULL`).
- Evaluation template export (`scripts/export_sentiment_eval_template.py --limit 100 --output ../docs/sentiment_eval_template.json`): wrote `57` scored records for `1.1.0` to [sentiment_eval_template.json](./sentiment_eval_template.json); `--evaluate` reported `annotated_count=0`, `unannotated_count=57`, `skipped_or_missing_predictions=0`, `measured_accuracy=null`, `macro_f1=null`, and `model_prediction_distribution={"positive": 0, "negative": 1, "neutral": 56}`.

## Unresolved Limitations (Milestone 7)
- `ProsusAI/finbert` carries `CC BY-NC-SA 4.0` restrictions (non-commercial, ShareAlike); commercial deployment requires an alternative permissively licensed model.
- Ground-truth human annotations have not been populated yet (`annotated_count=0` in `sentiment_eval_template.json`), so precision/recall/macro F1 on domain NIFTY/NSE/RBI texts remain unmeasured.
- Rule-based generic-title filtering catches company-name-only and boilerplate RSS labels without adding another NLP model, so novel uncommon corporate suffixes or nuanced non-company boilerplate headers could still pass through or need future rule expansion.
- English-only scope (`ProsusAI/finbert`); non-English text is explicitly skipped (`skipped_unsupported_language`).

---

## Previous Milestones
- **Milestone 6 — Financial Event Intelligence Engine (`2026-12-09`)**: Complete (12-category event taxonomy, conservative entity resolution, 6 PostgreSQL tables, Alembic `6a06b925c3e7`, `54 passed`).
- **Milestone 4 — News Persistence & Ingestion (`2026-12-09`)**: Complete (5 PostgreSQL tables, Alembic `05ca187a088d`, idempotent repository/service/CLI, `41 passed`).
- **Milestone 3 — Reliable News Acquisition & Trading Calendar (`2026-12-09`)**: Complete (`NSETradingCalendar`, `GDELTGKGAdapter`, `OfficialRSSAdapter`, `37 passed`).
- **Milestone 2 — Data Quality & Provider Feasibility (`2026-12-09`)**: Complete (6-month OHLCV + corporate actions, quote freshness, GDELT DOC validation, `26 passed`).
- **Milestone 1 — Data Provider Integration (`2026-12-09`)**: Complete (`NSEMarketDataMCPAdapter`, `GDELTDocAdapter`, `19 passed`).
- **Milestone 0 — Project Foundation (`2026-12-09`)**: Complete (PostgreSQL 17 + `pgvector`, FastAPI `/health`, Next.js `16.5.1`).
