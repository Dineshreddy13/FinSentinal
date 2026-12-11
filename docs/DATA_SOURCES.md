# Data Sources & Compliance Constraints

This document records the external data sources integrated in FinSentinel, observed capabilities and limitations across Milestones 1–3, configuration settings, and mandatory NSE/SEBI compliance boundaries.

## 1. NSE Market Data MCP & 2026 Trading Calendar

- **Role**: Market-data provider for NIFTY 50 equities (`NSEMarketDataMCPAdapter` via official Python `mcp` SDK `2.3.0` using Streamable HTTP) paired with `NSETradingCalendar` (`backend/app/services/trading_calendar.py`).
- **Configured Endpoints**:
  - **Bhavcopy MCP**: `https://mcp.nseindia.in/bhavcopy/cm/mcp` (`NSE_MCP_BHAVCOPY_URL`) — **25 tools discovered**.
  - **CM Market MCP**: `https://mcp.nseindia.in/cmmkt/mcp` (`NSE_MCP_CMMKT_URL`) — **18 tools discovered**.
- **Official 2026 Equity Holiday Calendar**:
  - **Circular / Source**: `NSE/CMTR/71775` (`https://www.nseindia.com/resources/exchange-communication-holidays`), verified on `2026-12-09`.
  - **Coverage**: 15 scheduled weekday equity holidays in 2026 plus the special weekend Muhurat Trading session on **Sunday, November 8, 2026** (Diwali Laxmi Pujan).
  - **Gap Classification**: All six weekday absences observed across `2026-06-08`–`2026-12-09` (`2026-06-26` Muharram, `2026-09-14` Ganesh Chaturthi, `2026-10-02` Gandhi Jayanti, `2026-10-20` Dussehra, `2026-11-10` Diwali-Balipratipada, `2026-11-24` Gurpurb) map cleanly to official NSE holidays (`0` missing regular weekday sessions). Live Bhavcopy MCP omitted `2026-11-08` (Sunday Muhurat Trading), surfacing `missing_trading_sessions=[2026-11-08]`.
- **Observed Limitations**:
  - `get_stock_history` caps each call at 3 months (`next_end_date` chaining required) and serves raw unadjusted prices (`unadjusted_prices=True`); multi-period returns require `get_corporate_actions` (`adjustmentFactor`).
  - Outside `09:15–15:30 IST` Mon–Fri, `cm_get_stock_quote` returns the last published session timestamp (`Asia/Kolkata` converted to UTC).
  - Unknown symbols return HTTP `200` JSON with `"error"` (mapped to non-retryable `ProviderClientError`).
- **NSE / SEBI Usage & Retention Restrictions**:
  - **SEBI Disclaimer**: All NSE MCP tools explicitly stipulate that data is for **educational and research purposes only**, is not investment advice, and requires consulting a SEBI-registered investment advisor for investment decisions.
  - **No persistence or redistribution**: Do **not** persist, cache durably, or redistribute NSE market data until applicable NSE India / exchange retention, licensing, and academic permissions are explicitly verified.
  - **No scraping / no model training**: Do not scrape NSE websites or train models on NSE market data.

## 2. GDELT 2.0 Incremental GKG Feed (Primary Global News Stream)

- **Role**: Primary incremental global news metadata feed (`GDELTGKGAdapter`), replacing GDELT DOC API as the primary GDELT source.
- **Discovery & Feed**: `https://data.gdeltproject.org/gdeltv2/lastupdate.txt` (`GDELT_GKG_LASTUPDATE_URL`), fetching **only** the latest `.gkg.csv.zip` file (no historical archive downloads).
- **Schema & Integrity Verification**:
  - Parses the documented **27-column tab-delimited GKG V2.1** schema (`GKGRECORDID`, `DATE`, `SourceCommonName`, `DocumentIdentifier`, `V1Themes`/`V2Themes`, `V1Organizations`/`V2Organizations`, `V1.5Tone`, `V2.1SharingImage`, `V2.1Extras`).
  - Enforces bounded streaming download (`GDELT_GKG_MAX_DOWNLOAD_BYTES=50000000`, `GDELT_GKG_MAX_UNCOMPRESSED_BYTES=250000000`) and verifies the **MD5 checksum** declared in `lastupdate.txt` before parsing.
- **Observed Limitation**:
  - During live verification (`2026-12-09T16:43Z`), `lastupdate.txt` advertised `20261209164500.gkg.csv.zip` (`6,007,597` bytes, MD5 `9ad990a031bbb42ae264b1f9b480d3ef`), while downloading that URL returned HTTP `404` (`cache-control: public, max-age=3600` on Google Cloud Storage CDN), whereas the preceding `163000` snapshot returned `200 OK`. `GDELTGKGAdapter` surfaces `404` explicitly as `ProviderClientError` rather than silently fishing in historical archives.

## 3. Official RSS Feeds (NSE India & Reserve Bank of India)

- **Role**: Primary official Indian corporate disclosure and regulatory news provider (`OfficialRSSAdapter`).
- **Configured Feeds (discovered from official RSS directory pages)**:
  - **NSE Corporate Announcements** (`nse_corporate_announcements`): `https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml` (directory: `https://www.nseindia.com/market-data/rss-feeds`)
  - **NSE Financial Results** (`nse_financial_results`): `https://nsearchives.nseindia.com/content/RSS/Financial_Results.xml` (directory: `https://www.nseindia.com/market-data/rss-feeds`)
  - **RBI Press Releases** (`rbi_press_releases`): `https://rbi.org.in/pressreleases_rss.xml` (directory: `https://www.rbi.org.in/Scripts/rss.aspx`)
  - **RBI Notifications** (`rbi_notifications`): `https://rbi.org.in/notifications_rss.xml` (directory: `https://www.rbi.org.in/Scripts/rss.aspx`)
- **Behavior & Observed Limitations**:
  - Extracts feed-provided title, HTML-stripped summary, publication timestamp (`Asia/Kolkata` IST normalized to UTC), original URL, source name, and `feed_id`. Never scrapes linked article/PDF pages.
  - Multiple items in `Financial_Results.xml` share the generic NSE portal link (`https://www.nseindia.com/companies-listing/corporate-filings-financial-results`); `deduplicate_articles` uses both `stable_id` (title + timestamp + canonical URL / `guid`) and cross-feed `canonical_url` so distinct filings are preserved while cross-feed duplicates collapse.
  - NSE RSS endpoints require an explicit `User-Agent` header (`PROVIDER_USER_AGENT`).

## 4. GDELT DOC 2.0 API (Optional Secondary Source)

- **Role**: Optional query-based recent news search (`GDELTDocAdapter` at `https://api.gdeltproject.org/api/v2/doc/doc`).
- **Constraints**: ~3-month rolling window, `maxrecords <= 250`, strict 1-request-per-5s rate limit (`429` without `Retry-After` header), and boolean `OR` terms must be wrapped in `(...)`. Enforces `GDELT_MIN_INTERVAL_SECONDS=5.5`.

## 5. Alpha Vantage (Evaluated Feasibility Candidate — Optional / Non-Primary)

- **Role**: Temporary evaluation adapter (`AlphaVantageAdapter` at `https://www.alphavantage.co/query`) implementing `MarketDataProvider` for BSE-suffixed Indian equities (`RELIANCE.BSE`, `INFY.BSE`, `TCS.BSE`), kept optional and **non-persistent**. See [PROVIDER_FEASIBILITY_ALPHA_VANTAGE.md](./PROVIDER_FEASIBILITY_ALPHA_VANTAGE.md) for the full Milestone 5 report.
- **Tier & Rate Limits**:
  - Free endpoints (`TIME_SERIES_DAILY`, `TIME_SERIES_WEEKLY`, `TIME_SERIES_WEEKLY_ADJUSTED`, `GLOBAL_QUOTE`, `SYMBOL_SEARCH`) are capped at **25 requests/day** and **5 requests/minute** (`ALPHA_VANTAGE_MIN_INTERVAL_SECONDS=12.5`).
  - `TIME_SERIES_DAILY_ADJUSTED` is **Premium-only**.
  - Educational/open-source unlimited request allowance requires explicit verification/approval from Alpha Vantage and cannot be assumed.
- **Cross-Exchange & Granularity Findings**:
  - Live BSE vs. NSE cross-exchange price comparison remains **unverified** because `ALPHA_VANTAGE_API_KEY` was not configured (`demo` data is excluded from cross-exchange comparisons). BSE and NSE prices must never be mixed silently because they represent separate exchange order books, liquidity pools, and closing auctions.
  - Weekly bars (~52 obs/year) are insufficient for primary daily portfolio-risk modeling (`VaR`/`ES`, rolling covariance).
  - `GLOBAL_QUOTE` provides date-only precision (`latest trading day`) and Meta Data hardcodes `"US/Eastern"` even for `.BSE` tickers.
- **Licensing / ToS Restrictions (`terms_of_service/`, reviewed `2026-12-09`)**:
  - Default license is restricted to **private, individual, non-commercial use** (Section 2(a)); institutional/corporate use, multi-user dashboards, redistribution, or public AI apps require written/commercial licensing.

## 6. Financial Event Intelligence Extraction Baseline (Milestone 6)

- **Deterministic Baseline Only**: Events are extracted from persisted `news_items` using a versioned keyword/phrase + GKG-theme rule taxonomy (`TAXONOMY_VERSION="1.0.0"`, `EXTRACTION_VERSION="1.0.0"`), without LLMs, FinBERT, or embeddings.
- **Conservative Entity Resolution**: Uses exact and normalized alias matching (`EntityResolver`) with explicit `resolved`, `ambiguous`, and `unresolved` states; fuzzy guessing is disallowed.
- **Limitations**:
  - Initial Milestone 6 canonical seed covered 24 entities; expanded in Milestone 12 (`2026-12-10`) to **53 canonical seeds** covering all **50 active NIFTY 50 constituents** (verified via NSE Indices / live NSE MCP `nse_lookup_symbol` & `search_symbols`), `1` inactive historical pre-demerger ticker (`NSE:TATAMOTORS`, last traded `2025-10-23`, superseded by `NSE:TMPV`), plus `REG:RBI` and `REG:SEBI`. Smaller non-NIFTY 50 NSE-listed issuers in live RSS feeds remain explicitly recorded as `unresolved` with `needs_review=True`.
  - Rule-based extraction can miss nuanced phrasing outside the current 12-category rule table and emits no event when no rule matches.
  - `extraction_confidence` reflects rule-matching signal strength (`0.45`–`0.99`) and is kept strictly separate from `factual_certainty` (`official_regulatory_disclosure` vs. `unverified_media_report`).

## 7. FinBERT Local Sentiment Model (Milestone 7)

- **Model ID**: `ProsusAI/finbert`
- **Pinned Immutable Revision**: `0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031`
- **Architecture & Labels**: BERT-base (`max_position_embeddings=512`), 3-class sequence classification (`0: positive`, `1: negative`, `2: neutral`, read and validated from `config.id2label`).
- **License & Restrictions (`CC BY-NC-SA 4.0`)**:
  - **Attribution**: Dogu Araci (2019), *FinBERT: Financial Sentiment Analysis with Pre-trained Language Models* (`arXiv:1908.10063`, ProsusAI). Fine-tuned on **Financial PhraseBank** (Malo et al., 2014, *JASIST* 65(4):782–796, `CC BY-NC-SA 3.0`) and pre-trained on a Reuters TRC2 subset (distributed by NIST under its own access terms).
  - **NonCommercial (`NC`)**: Restricted strictly to academic/non-commercial research inference; commercial deployment requires separate licensing.
  - **ShareAlike (`SA`) & Inference-Only Rule**: FinSentinel uses `ProsusAI/finbert` strictly for **local inference only** (no fine-tuning or model training on NSE or news corpora).
  - **Input Quality & Language Boundaries**: English (`en`) only. Empty segments (`skipped_empty`), non-English text (`skipped_unsupported_language`), and non-informative inputs such as bare company-name RSS titles (`skipped_non_informative`, e.g., `company_name_only_title` / `generic_non_descriptive_title`) are skipped explicitly with null labels/probabilities and are never defaulted to `neutral`.
  - **Interpretation Boundary**: Softmax probabilities represent `model_confidence`, never factual certainty, financial impact, or return predictions.

## 8. Local RAG Embedding Model (`BAAI/bge-small-en-v1.5`, Milestone 10)

- **Model ID**: `BAAI/bge-small-en-v1.5`
- **Pinned Immutable Revision**: `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`
- **License**: **MIT License** (per model card metadata on Hugging Face Hub; permits academic and local inference use cleanly without paid APIs or external hosted calls).
- **Architecture & Vector Specification**:
  - BERT-small (`max_position_embeddings=512`), `hidden_size=384` explicit `pgvector` dimension (`Vector(384)`), CLS token pooling (`pooling_mode_cls_token: true`) followed by L2 unit normalization.
  - Retrieval query prefix per model documentation: `"Represent this sentence for searching relevant passages: "` (passages are embedded without prefix).
- **Indexed Knowledge Boundary**:
  - Indexes strictly persisted PostgreSQL `news_items` (titles and summaries, skipping generic company-only / empty inputs explicitly), structured `financial_events` with traceable `event_evidence`, and explicitly provided authorized research documents (`authorized_document`).
  - Zero full-article web scraping and zero paid embedding APIs; model loads lazily outside FastAPI startup and `/health`.
- **Epistemic Boundary**:
  - Dense cosine similarity (`1 - cosine_distance`), PostgreSQL `ts_rank_cd` lexical scores, and Reciprocal Rank Fusion (`RRF`) combined scores reflect query-to-passage relevance only and never represent factual certainty, investment recommendations, or causal financial impact.

## 9. Additional Free Official Indian Sources Evaluated (Milestone 12, `2026-12-10`)

- **SEBI Official RSS (`https://www.sebi.gov.in/sebirss.xml`)**:
  - *Observed Probe*: `200 OK` (`text/xml`, `17,864` bytes, `30` latest circulars/orders/press releases, `+0530` IST `pubDate`).
  - *Licensing / Terms*: SEBI Copyright Policy on `sebi.gov.in` requires obtaining **prior email permission from SEBI** before reproducing website material.
  - *Decision*: **Deferred** (`deferred_permission_required`) — not added to ingestion until formal academic permission is secured.
- **PIB Official RSS (`https://pib.gov.in/RssMain.aspx`)**:
  - *Observed Probe*: Open government terms permit free reproduction with source attribution (excluding third-party copyright material), **however** the English national feed (`ModId=6&Lang=1&Regid=1`) returned an empty `243`-byte XML channel (`0` items) and the portal-linked `Regid=3` redirected to Hindi feed `lang=2&reg=48` (`20` items with null `<pubDate>` tags).
  - *Decision*: **Deferred** (`deferred_unusable_feed`) — not implemented due to unavailable English/timestamped RSS stream.
- **BSE Official RSS Feeds (`https://www.bseindia.com/data/xml/announcements.aspx`, `notices.xml`, `CorpActionFeed.aspx`)**:
  - *Observed Probe*: `200 OK` (`~1.38 MB` / `4,126` announcement items; `2` notices; `90` corporate actions with null `pubDate`).
  - *Licensing / Terms*: BSE Copyright Policy restricts unauthorized automated mass extraction and redistribution without prior written permission; BSE tickers must remain strictly segregated from NSE canonical entities.
  - *Decision*: **Deferred** (`deferred_permission_required`).
- **Company Investor Relations (IR) Websites**:
  - *Decision*: **Disallowed** (`disallowed_scraping`) — no uniform open machine-readable IR RSS standard exists, and website scraping violates repository rules.

## Mandatory Compliance & Usage Rules
1. **No NSE website scraping** and **no scraping of full RSS article pages**.
2. **No assumed rights / no unauthorized NSE persistence**: Do not persist or redistribute NSE market data until permissions are verified.
3. **FinBERT inference only**: Do not train or fine-tune models on NSE data.
4. **Zero paid APIs or API keys**.
5. **No fabricated data or silent mock fallbacks**.
6. **Dataset hygiene**: Raw responses and downloaded datasets must never be exposed in reports or committed to git.
