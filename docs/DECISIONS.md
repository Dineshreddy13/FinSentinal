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

## ADR-007: Calendar-Aware Gap Detection & GKG/RSS Primary News Architecture
- **Status**: Accepted
- **Context**: Milestone 2 revealed six shared missing weekdays across NIFTY 50 history and showed GDELT DOC API suffers intermittent IP-level HTTP 429 rate-limiting.
- **Decision**:
  1. Encode the official NSE 2026 equity holiday calendar (`NSE/CMTR/71775`) and special Muhurat Trading session in `NSETradingCalendar`, distinguishing scheduled holidays from genuine missing trading sessions without guessing unsupported years.
  2. Shift primary global news ingestion design to incremental GDELT 2.0 GKG (`lastupdate.txt` + bounded download + MD5 verification + 27-column TSV parsing) paired with official NSE/RBI RSS feeds (`OfficialRSSAdapter`, feed-only parsing without article scraping), preserving `GDELTDocAdapter` as optional.
  3. Deduplicate news using both `stable_id` (preserving distinct filings that share a generic NSE portal URL) and cross-feed `canonical_url`.
- **Consequences**: Eliminates false-positive holiday gap alarms, avoids GDELT DOC 429 bottlenecks as primary feed, and keeps full-article scraping strictly out of bounds.

## ADR-008: Idempotent PostgreSQL News Persistence & Checkpoint Recovery
- **Status**: Accepted
- **Context**: Milestone 4 persists normalized news/disclosures from GDELT GKG and official NSE/RBI RSS feeds without persisting NSE market prices and without adding background schedulers or message brokers.
- **Decision**: Model five PostgreSQL tables (`news_sources`, `news_items`, `news_item_entities`, `ingestion_runs`, `ingestion_checkpoints`) with UTC timestamps, unique constraints on `stable_id` and `(source_id, external_id)`, and `COALESCE`-preserving `ON CONFLICT DO UPDATE` upserts so `first_seen_at_utc` and existing non-null metadata are never overwritten by sparse updates. Wrap batch persistence in nested savepoints so failed batches roll back cleanly without advancing checkpoints, and retry GDELT GKG HTTP `404` with at most one bounded manifest refresh.
- **Consequences**: Repeated manual ingestion runs remain strictly idempotent, failed batches are recoverable on re-run, and NSE market-price persistence remains disabled.

## ADR-009: Defer Primary Market-Data Persistence After Alpha Vantage Evaluation
- **Status**: Accepted
- **Context**: Milestone 5 evaluated Alpha Vantage (`RELIANCE.BSE`, `INFY.BSE`, `TCS.BSE`) as a candidate free market-data provider alongside existing NSE MCP (`RELIANCE`, `INFY`, `TCS`).
- **Decision**: Retain `AlphaVantageAdapter` strictly as an optional feasibility/cross-check adapter behind `MarketDataProvider` without adopting it as FinSentinel's primary daily NIFTY 50 risk data source or adding price-persistence tables.
- **Rationale**:
  1. `TIME_SERIES_DAILY_ADJUSTED` is Premium-only; free endpoints are capped at 25 requests/day (educational unlimited allowance is not automatic).
  2. Indian coverage uses `.BSE` tickers whose closes cannot be assumed identical to NSE closes (live BSE vs. NSE price comparison remains unverified without an authenticated key).
  3. Weekly data (~52 obs/year) masks intra-week risk and weakens daily covariance/VaR estimates.
  4. Alpha Vantage Terms of Service Section 2(a) restrict default access to private, individual, non-commercial use without institutional/multi-user redistribution rights, and NSE MCP retention permissions also remain unresolved.
- **Consequences**: No market-price database schemas are added; both NSE MCP and Alpha Vantage remain non-persistent until explicit academic/institutional licensing is secured.

## ADR-010: Deterministic Financial Event Intelligence, Fingerprinting & Conservative Entity Resolution
- **Status**: Accepted
- **Context**: Milestone 6 transforms persisted news items into deduplicated, evidence-backed financial events without LLMs, FinBERT, embeddings, or speculative severity scores.
- **Decision**:
  1. Model six PostgreSQL tables (`entities`, `entity_aliases`, `financial_events`, `event_entities`, `event_evidence`, `news_item_processing_states`) with UTC timestamps and per-item `extraction_version` tracking for incremental reprocessing.
  2. Resolve entities strictly via exact and normalized alias matching (`EntityResolver`), tagging shared group tokens (e.g., `"Tata"`, `"HDFC"`, `"Bajaj"`) as `ambiguous` and unmapped companies as `unresolved` with `needs_review=True` rather than using fuzzy matching.
  3. Compute `event_fingerprint` as SHA-256 over `extraction_version | event_category | utc_date_bucket | sorted_entity_scope | sorted_matched_terms` so duplicate reports of the same event merge into `event_evidence` while distinct events for the same company on the same day stay separate.
  4. Separate `extraction_confidence` from `factual_certainty` (`official_regulatory_disclosure` vs. `unverified_media_report`).
- **Consequences**: Extraction is reproducible, auditable, and idempotent; entities outside the initial seed registry require manual review or seed expansion until future milestones.

## ADR-011: Local Lazy FinBERT Inference & Append-Only Sentiment Persistence
- **Status**: Accepted
- **Context**: Milestone 7 adds local English financial sentiment scoring (`ProsusAI/finbert`) for persisted news headlines and summaries without paid hosted APIs, model fine-tuning, or overwriting historical model outputs.
- **Decision**:
  1. Pin `ProsusAI/finbert` to immutable commit SHA `0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031` (`CC BY-NC-SA 4.0`), default to CPU (`FINBERT_DEVICE=cpu` with explicit `"cuda"` opt-in), and load weights lazily on demand rather than during FastAPI startup or `/health` checks.
  2. Validate `config.id2label` against `{positive, negative, neutral}`, split long summaries into sentence-aware chunks (`<= 510` content tokens) instead of truncating, and skip empty or non-English segments explicitly.
  3. Persist segment scores in `news_item_sentiments` with an append-only composite unique constraint `(news_item_id, segment_type, segment_index, input_hash, model_id, model_revision, inference_version)` plus cursor tracking in `sentiment_processing_states`, ensuring new model revisions or modified inputs never overwrite prior outputs.
  4. Provide an unannotated human-evaluation template and deterministic metrics (`accuracy`, per-class `precision`/`recall`/`F1`, `macro F1`, confusion matrix) without fabricating ground-truth labels.
- **Consequences**: Supports reproducible offline inference, preserves full historical auditability across model upgrades, and keeps API startup fast and dependency-isolated.

## ADR-012: Sentiment Input Quality Filtering & Non-Neutral Skip Semantics
- **Status**: Accepted
- **Context**: NSE corporate announcement and financial result RSS `<title>` fields often consist solely of company legal names (e.g., `Websol Energy System Limited`, `Gammon India Limited`) or boilerplate labels rather than descriptive event text, causing FinBERT to emit uninformative `neutral` predictions.
- **Decision**:
  1. Add deterministic pre-inference segment screening (`assess_segment_informativeness`) to skip company-name-only titles (`company_name_only_title`), generic boilerplate titles/labels (`generic_non_descriptive_title`), and short non-descriptive segments (`non_informative_short_segment`) with `status="skipped_non_informative"` and explicit `skip_reason`.
  2. Evaluate headlines and summaries independently so items with a skipped generic title still score informative summaries, and keep skipped/missing segments strictly `None` across `predicted_label`, `model_confidence`, and class probabilities (enforced by model validation and counted separately in evaluation metrics; never mapped to `neutral`).
  3. Bump default `finbert_inference_version` from `1.0.0` to `1.1.0` so existing `1.0.0` rows in `news_item_sentiments` remain preserved append-only while PostgreSQL records updated `1.1.0` predictions and skip statuses alongside `segments_scored`, `segments_skipped`, `segments_failed`, and `skip_reasons` reporting.
- **Consequences**: Eliminates false `neutral` scores on company-only RSS headers without changing `ProsusAI/finbert` weights or introducing extra NLP models, while retaining historical provenance.

## ADR-013: Portfolio Management & Deterministic Event Exposure Intelligence
- **Status**: Accepted
- **Context**: Milestone 8 adds multi-portfolio tracking and deterministic exposure analysis over persisted financial events without market-price dependencies, predicted losses, optimization, covariance, authentication, LLMs, or FinBERT sentiment inputs.
- **Decision**:
  1. Persist `portfolios` and `portfolio_holdings` in PostgreSQL with `entity_id` referencing `entities.id` (`entity_type == "company"`), DB-level `CHECK (allocation_pct > 0 AND allocation_pct <= 100)`, `UNIQUE (portfolio_id, entity_id)` preventing duplicate companies per portfolio, and transactional total allocation validation of `100.00% ± 0.01%` (`ALLOCATION_TOLERANCE_PCT = 0.01`).
  2. Calculate **Direct Portfolio Exposure ($E$)** as the sum of weights of uniquely matched directly affected holdings ($E = \sum_{h \in H_{\text{direct}}} w_h$), ensuring multiple events or multiple entity mentions within an event never double-count a holding's weight.
  3. Calculate **Sector-Level Exposure** separately via explicit affected-sector relationships or narrowly validated regulatory policy rules (refined in `ADR-014`), while excluding any holding already directly matched on the same event from sector spillover.
  4. Report ambiguous and unresolved `EventEntity` mentions separately (`ambiguous_or_unresolved`) with candidate tickers where applicable, never coercing them into `direct_exposure_pct` or inventing unverified supply-chain links.
  5. Perform Next.js portfolio CRUD mutations exclusively via Next.js Server Actions (`portfolios/actions.ts`) using server-only `BACKEND_API_URL`.
- **Consequences**: Provides reproducible, auditable direct/sector/ambiguous portfolio diagnostics without market-data licensing coupling, speculative return/loss modeling, or client-to-backend secret leakage.

## ADR-014: Narrow Exposure Attribution & Regulator Role Separation
- **Status**: Accepted
- **Context**: Unconditional `REG:RBI -> Financial Services` mapping attributed unrelated RBI press releases (e.g., targeted co-operative bank Section 35A directions, Payments Regulatory Board meetings, Sovereign Gold Bonds, non-resident debt notifications, primary-dealer facilities) across all Financial Services portfolio holdings solely because `REG:RBI` appeared with `relationship_role="regulator"`.
- **Decision**:
  1. Require explicitly affected company roles (`DIRECT_AFFECTED_ROLES`: `subject`, `primary_subject`, `affected_entity`, `acquirer`, `target`, `counterparty`, `issuer`, `borrower`, `defendant`) for both direct company matching and peer company sector spillover (`affected_company_sector_match`). Regulator, source, publisher, and passive `mentioned` roles never count as affected company/sector proof.
  2. Support explicit sector-level roles (`EXPLICIT_SECTOR_ROLES`: `affected_sector`, `sector_directive`, `sector_subject`).
  3. Narrow `REG:RBI` -> `Financial Services` mapping strictly to `macroeconomic_events` or `regulatory_policy` events whose evidence matches validated banking/monetary-policy sector terms (`crr`, `slr`, `bank rate`, `repo rate`, `monetary policy statement`, `scheduled commercial bank`, `nbfc`, etc.) while explicitly excluding targeted non-sector circulars (co-operative banks, Sovereign Gold Bonds, primary-dealer facilities, PRB meetings, non-resident debt rules).
  4. Include traceable `matching_rationale` alongside evidence links on every direct and sector exposure match without modifying portfolio allocation formulas or frontend code.
- **Consequences**: Eliminates false-positive sector exposure from incidental regulator/source mentions while preserving transparent traceability on genuine banking-sector policy events (1 of 17 persisted RBI events in live PostgreSQL verification).

## ADR-015: Provider-Independent Quantitative Portfolio Risk & Scenario Engine
- **Status**: Accepted
- **Context**: Milestone 9 requires deterministic return, covariance, correlation, volatility, Sharpe ratio, drawdown, VaR/CVaR, and hypothetical scenario calculations over persisted portfolio allocations without persisting market data, adding new providers, exhausting Alpha Vantage quota, or predicting losses from news/event exposure.
- **Decision**:
  1. Define a strict Pydantic v2 input contract (`AuthorizedPriceSeries`, `PriceObservation`, `DataFrequency`, `AdjustmentBasis` in `risk_contracts.py`) requiring canonical entity/exchange/currency/frequency/source/revision/adjustment metadata and strictly ascending finite positive adjusted closes; cross-series checks reject mixed exchanges, mixed currencies (or mismatches against `portfolio.base_currency`), incompatible frequencies, and mixed adjustment bases.
  2. Define `AuthorizedHistoricalPriceProvider` protocol in `integrations/market_data/base.py` so multiple future authorized sources can plug in cleanly without assuming NSE/Alpha Vantage retention rights or executing automatic API calls.
  3. Compute deterministic formulas in `risk_engine.py`: period simple & log returns, strict date-intersection alignment with dropped-date warnings, sample covariance & correlation ($ddof=1$), frequency-aware annualization ($252$ daily / $52$ weekly / $12$ monthly), geometric annualized returns $(V_T)^{N/T}-1$, configurable annual risk-free rate (`RISK_FREE_RATE_ANNUAL=0.06` converted via $(1+r_f)^{1/N}-1$) for annualized Sharpe, peak-to-trough drawdown, and empirical left-tail historical VaR (`var_confidence_level=0.95`) & CVaR (`mean(tail <= threshold)`). Return `None` explicitly for undefined correlation or Sharpe when variance is zero.
  4. Provide stateless `POST /api/v1/portfolios/{id}/risk` and `POST /api/v1/portfolios/{id}/scenarios` endpoints evaluating fixed portfolio weights with explicit assumption lists and boundary notes separating hypothetical asset shocks from event exposure percentages.
- **Consequences**: Guarantees mathematical reproducibility and zero unauthorized market-price persistence, optimization, or LLM involvement; empirical VaR/covariance accuracy depends on obtaining sufficient authorized historical observations in future milestones.

## ADR-016: Local `BAAI/bge-small-en-v1.5` Embeddings & Hybrid `pgvector` + FTS RRF Retrieval
- **Status**: Accepted
- **Context**: Milestone 10 requires local, evidence-grounded hybrid retrieval over persisted news titles/summaries, structured financial events/evidence, and explicitly authorized documents without LLM answer synthesis, web scraping, or paid embedding APIs.
- **Decision**:
  1. Select `BAAI/bge-small-en-v1.5` (`MIT` license, pinned commit SHA `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, `384` vector dimensions, CLS pooling + L2 normalization) run locally via `torch`/`transformers` with lazy initialization (`LocalEmbeddingService`) outside application startup and `/health`.
  2. Store normalized documents (`rag_documents`), linked entities (`rag_document_entities`), and chunks (`rag_document_chunks`) in PostgreSQL 17 with `pgvector` `1.0.0` (`Vector(384)` HNSW cosine index `vector_cosine_ops`) and a persisted generated `TSVECTOR` (`to_tsvector('english', chunk_text)`) indexed via GIN.
  3. Deduplicate content deterministically via SHA-256 `content_hash` (recording duplicate hashes explicitly as `status="skipped"`, `skip_reason="duplicate_content_hash"`), skip generic/non-informative news inputs cleanly, isolate per-document failures inside `begin_nested()` savepoints, and replace stale chunks transactionally when document content, `RAG_PIPELINE_VERSION`, or model revision changes.
  4. Fuse filtered `pgvector` cosine candidates and PostgreSQL `ts_rank_cd` (disjunctive tokenized `to_tsquery`) candidates via weighted Reciprocal Rank Fusion ($w_s / (k + \text{rank}_s) + w_l / (k + \text{rank}_l)$, default $k=60$), returning separate semantic, lexical, and RRF scores, canonical URLs, UTC timestamps, and an explicit non-factual boundary disclaimer.
- **Consequences**: Zero external embedding API dependencies, deterministic reproducible chunking/deduplication, fast indexed hybrid search inside existing PostgreSQL infrastructure, and clean separation between retrieval relevance scores and factual verification or future LLM synthesis.

## ADR-017: Local Ollama Structured Multi-Agent Orchestration & Strict Evidence Boundaries
- **Status**: Accepted
- **Context**: Milestone 11 requires coordinating RAG retrieval, persisted event intelligence, persisted FinBERT sentiment, deterministic portfolio exposure, and quantitative portfolio risk behind natural-language queries using local Ollama without paid APIs, unconstrained agent loops, synthetic fallback data, or personalized investment advice.
- **Decision**:
  1. Connect to local Ollama (`http://127.0.0.1:11434`, configured `OLLAMA_MODEL`, e.g., `qwen2.5-coder:3b`) solely through `OllamaClient` (`/api/tags` + `/api/chat`) using Pydantic JSON Schema structured outputs (`IntentClassificationPlan`, `SynthesizedAnswerPayload`). Model pulling (`/api/pull`) is strictly disabled; missing models, connection errors, timeouts, and schema validation failures are surfaced explicitly as `unavailable` or `failed`.
  2. Restrict orchestration to a deterministic allowlisted registry (`_ALLOWLISTED_SPECIALISTS`: `research`, `event_intelligence`, `sentiment`, `portfolio_exposure`, `portfolio_risk`), preventing duplicate specialist calls, recursive agent invocation, and arbitrary LLM-driven function execution.
  3. Execute independent DB-backed specialists via isolated short-lived SQLAlchemy sessions (`SessionLocal`) under bounded `asyncio.Semaphore(ASSISTANT_MAX_CONCURRENCY)` concurrency and per-agent `asyncio.wait_for` timeouts; validate `portfolio_id` against PostgreSQL up front (HTTP `404` on unknown portfolio).
  4. Never re-run FinBERT or event extraction during assistant queries, never include skipped sentiment segments in distributions, and return `portfolio_risk` with `status="unavailable"` when no authorized historical price provider is configured rather than using synthetic fixtures.
  5. Deterministically validate cited evidence IDs and URLs against the specialist evidence catalog, override zero-evidence synthesis outputs to prevent pre-trained parametric hallucination when no specialist succeeded, and inject explicit non-advice boundaries whenever buy/sell advice phrasing is detected.
- **Consequences**: Reproducible, inspectable multi-agent traces with strict isolation between persisted facts, ML predictions, deterministic portfolio calculations, and unavailable capabilities.

## ADR-018: Full NIFTY 50 Registry Expansion, Demerger Lineage, & Unannotated Agent Evaluation
- **Status**: Accepted
- **Context**: Milestone 12 requires auditing and expanding the canonical entity registry from 22 companies to all 50 active NIFTY 50 constituents using verified NSE sources while handling historical constituent changes cleanly, evaluating free official Indian sources, and building a reproducible multi-agent evaluation harness without fabricating missing news records or human ground-truth labels.
- **Decision**:
  1. Verify all 50 current constituents against NSE Indices (`niftyindices.com`) and live NSE MCP (`nse_lookup_symbol`, `search_symbols` on `2026-12-10`), adding the 29 missing companies (`ADANIENT`, `ADANIPORTS`, `APOLLOHOSP`, `ASIANPAINT`, `BAJAJFINSV`, `BEL`, `CIPLA`, `COALINDIA`, `DRREDDY`, `EICHERMOT`, `ETERNAL`, `GRASIM`, `HINDALCO`, `INDIGO`, `JIOFIN`, `JSWSTEEL`, `M&M`, `MAXHEALTH`, `NESTLEIND`, `ONGC`, `POWERGRID`, `SBILIFE`, `SHRIRAMFIN`, `TATACONSUM`, `TECHM`, `TITAN`, `TMPV`, `TRENT`, `ULTRACEMCO`) and aligning `NSE:RELIANCE` sector to `"Oil, Gas & Consumable Fuels"`.
  2. Preserve historical `NSE:TATAMOTORS` (`is_active=False`, suspended `2025-10-23` post-demerger) alongside live active constituent `NSE:TMPV` (`Tata Motors Passenger Vehicles Limited`) so existing foreign keys, portfolios, and `"Tata"` ambiguity checks stay unbroken while marking `is_active` accurately in PostgreSQL via `EventRepository.seed_entities`.
  3. Keep newly evaluated free sources (`SEBI RSS`, `PIB RSS`, `BSE RSS`, corporate IR portals) deferred and explicitly documented rather than ingesting feeds whose copyright/permission terms or English timestamp quality fail repository standards.
  4. Separate reproducible deterministic system metrics (intent match, allowlist routing match, citation grounding, zero-evidence abstention, unavailable risk reporting, advice refusal, latency) from unannotated human evaluation templates (`docs/assistant_eval_template.json` with `null` human fields), never fabricating relevance accuracy prior to human review.
- **Consequences**: Complete canonical coverage of all 50 NIFTY 50 constituents (`53` total canonical seeds including legacy `TATAMOTORS` and `RBI`/`SEBI`) paired with transparent company-level coverage gap reporting and reproducible benchmark verification.
