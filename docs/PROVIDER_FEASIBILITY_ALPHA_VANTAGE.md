# Alpha Vantage Provider Feasibility Report (Milestone 5)

**Evaluation Date (UTC)**: `2026-12-09T17:00:12Z`  
**Adapter**: `AlphaVantageAdapter` (`backend/app/integrations/market_data/alpha_vantage.py`, implementing `MarketDataProvider`)  
**Evaluation Script**: `backend/scripts/evaluate_alphavantage.py`

---

## 1. Actual Live Test Results

- **API Key Status**: `ALPHA_VANTAGE_API_KEY` was **not configured** in `.env` or shell environment (`api_key_configured=false`, `demo_mode_used=true`). No credentials were logged or fabricated.
- **Documented `demo` Endpoint Schema Probes (Live HTTP `200`)**:
  - `TIME_SERIES_DAILY` (`RELIANCE.BSE`, `apikey=demo`), `TIME_SERIES_WEEKLY` (`IBM`, `apikey=demo`), `TIME_SERIES_WEEKLY_ADJUSTED` (`IBM`, `apikey=demo`), `GLOBAL_QUOTE` (`IBM`, `apikey=demo`), and `SYMBOL_SEARCH` (`tencent`, `apikey=demo`) confirmed JSON response schemas.
  - `TIME_SERIES_WEEKLY` (`RELIANCE.BSE`, `apikey=demo`): **Rejected** with `"Information"` notice requiring a personal API key (`25 req/day` free key).
- **Key-Gated Evaluations (`RELIANCE.BSE`, `INFY.BSE`, `TCS.BSE`)**:
  - Live `TIME_SERIES_WEEKLY`, `TIME_SERIES_WEEKLY_ADJUSTED`, `GLOBAL_QUOTE`, and `SYMBOL_SEARCH` for `RELIANCE.BSE`, `INFY.BSE`, and `TCS.BSE` were skipped cleanly because `ALPHA_VANTAGE_API_KEY` is absent; mocked unit tests in `backend/tests/test_alpha_vantage_and_feasibility.py` verify parsing and error handling for all three `.BSE` symbols.

---

## 2. Historical Coverage, Free vs. Premium Endpoints & Freshness

| Endpoint | Tier | Coverage / Precision | Observed Notes |
| --- | --- | --- | --- |
| `TIME_SERIES_DAILY_ADJUSTED` | **Premium** | 25+ years daily adjusted + splits/dividends | Marked `Premium` in official Alpha Vantage documentation; unavailable on free tier. |
| `TIME_SERIES_DAILY` | Free (`25 req/day`) | 25+ years daily **unadjusted** OHLCV | Verified live on `RELIANCE.BSE` (`demo`); raw unadjusted closes only. |
| `TIME_SERIES_WEEKLY` | Free (`25 req/day`) | 25+ years weekly unadjusted OHLCV | Last trading day of each week; ~52 bars/year. |
| `TIME_SERIES_WEEKLY_ADJUSTED` | Free (`25 req/day`) | 25+ years weekly adjusted close + dividend amount | Verified schema via `demo` (`IBM`); includes `5. adjusted close` and `7. dividend amount`, but no explicit split ratio events. |
| `GLOBAL_QUOTE` | Free (`25 req/day`) | End-of-day snapshot (`07. latest trading day`) | **Date-only** precision (`YYYY-MM-DD`), updated end-of-day by default — lacks intraday IST timestamp granularity (`cm_get_stock_quote` provides `HH:MM:SS`). |
| `SYMBOL_SEARCH` | Free (`25 req/day`) | Keyword symbol lookup (`bestMatches`) | Returns `region`, `marketOpen`/`marketClose`, `timezone`, `currency`, `matchScore`. |

**Metadata Quirk Observed Live**: Alpha Vantage `"Meta Data"` returned `"4. Time Zone": "US/Eastern"` / `"5. Time Zone": "US/Eastern"` even on `RELIANCE.BSE` responses.

---

## 3. Cross-Exchange Comparison: BSE (`RELIANCE.BSE`) vs. NSE (`RELIANCE`)

- **Live Comparison Status**: **Unverified** (`ALPHA_VANTAGE_API_KEY` was not configured; `demo` endpoint payloads are excluded from cross-exchange price comparison to maintain strict data provenance).
- **Why BSE and NSE prices must never be mixed silently**:
  1. Separate exchange order books, liquidity depth, and closing auctions can produce distinct daily close prices and traded volumes.
  2. Mixing BSE and NSE closes across days injects artificial return noise into volatility, correlation, beta, and VaR/ES estimates.
  3. Adjusted vs. unadjusted bases and `.BSE` vs. NSE ticker namespaces must remain explicitly separated.

---

## 4. Sufficiency of Weekly Data for Portfolio-Risk Experiments

**Conclusion**: Weekly data is **not sufficient** for FinSentinel's primary daily portfolio-risk modeling (`VaR`, `Expected Shortfall`, rolling covariance, and drawdown sensitivity), though it may suffice for coarse long-horizon factor/allocation backtests:
1. **5x smaller sample size**: ~52 weekly observations/year vs. ~252 daily observations/year yields noisy covariance matrices across 50 NIFTY stocks (`N=50` assets vs. `T=52` weeks/year is near-singular without multi-year lookbacks or shrinkage).
2. **Masked intra-week risk**: Intra-week volatility spikes, gap-downs, and stop-loss breaches disappear inside weekly high/low bars.
3. **Corporate-action & news misalignment**: Weekly closing dates do not align cleanly with event-study windows around NSE/RBI news or corporate action ex-dates.

---

## 5. Rate Limits & Error Handling

- **Standard free tier**: **25 API requests/day** and **5 requests/minute** (`alpha_vantage_min_interval_seconds=12.5` enforced by adapter). Demo URLs additionally enforce <= `2 req/s`.
- **Error payloads**: Alpha Vantage returns **HTTP `200`** with JSON `"Error Message"` (invalid call -> `ProviderClientError`), `"Note"` / `"Information"` for rate-limit/quota exhaustion (`ProviderRateLimitError`), and `"Information"` mentioning premium endpoints (`ProviderClientError`, never retried).
- **Educational allowance**: Alpha Vantage Support states unlimited requests are offered for *verified* open-source or educational projects, but approval is manual and **not assumed** on a standard free key.

---

## 6. Licensing & Terms of Service Status

Reviewed `https://www.alphavantage.co/terms_of_service/` (PDF) and `https://www.alphavantage.co/support/` on `2026-12-09`:

- **Educational-project eligibility**: Support mentions unlimited API requests for *verified* educational/open-source projects; requires explicit verification/approval from Alpha Vantage (`support@alphavantage.co`).
- **Institutional / research restrictions**: Terms of Service Section 2(a) restrict the default license to **private, individual, non-commercial use**. Using the platform on behalf of an organization/corporation, advisory entity, or allowing any third party to access data directly/indirectly is classified as **commercial use**.
- **Data storage permissions**: Individual local analysis/caching is typical for private use; bulk replication or multi-user shared database redistribution requires written/commercial authorization.
- **Display & redistribution permissions**: Displaying feeds on multi-user/public dashboards or redistributing data is prohibited under the default personal license.
- **AI inference & publication restrictions**: Individual research workflows (including MCP/LLM queries) are permitted privately; powering public-facing AI services or publishing redistributed datasets requires commercial/written licensing.

---

## 7. Recommended Provider Strategy & Unresolved Limitations

- **Recommended Strategy**:
  1. **Do not** adopt Alpha Vantage's free tier as FinSentinel's primary daily NIFTY 50 risk data source (25 req/day cap, `TIME_SERIES_DAILY_ADJUSTED` is Premium, BSE-only Indian symbols, and personal-only ToS).
  2. Retain `AlphaVantageAdapter` as an optional cross-exchange verification adapter behind `MarketDataProvider`.
  3. Keep `NSEMarketDataMCPAdapter` optional and strictly **non-persistent** until NSE India data-retention, academic, and redistribution permissions are resolved.
  4. Gate persistent equity OHLCV ingestion on securing explicit academic/institutional data rights (NSE India / verified educational data agreement) or an approved open/licensed academic dataset.
- **Unresolved Limitations**:
  - Live `RELIANCE.BSE` weekly/quote/search, `INFY.BSE`/`TCS.BSE` tests, and live BSE/NSE cross-exchange price comparisons remain **unverified** because `ALPHA_VANTAGE_API_KEY` was not configured.
  - Institutional/multi-user academic usage for both NSE MCP and Alpha Vantage lacks written redistribution/persistence approval.
