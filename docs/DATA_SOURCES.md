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

## Mandatory Compliance & Usage Rules
1. **No NSE website scraping** and **no scraping of full RSS article pages**.
2. **No assumed rights / no unauthorized NSE persistence**: Do not persist or redistribute NSE market data until permissions are verified.
3. **FinBERT inference only**: Do not train or fine-tune models on NSE data.
4. **Zero paid APIs or API keys**.
5. **No fabricated data or silent mock fallbacks**.
6. **Dataset hygiene**: Raw responses and downloaded datasets must never be exposed in reports or committed to git.
