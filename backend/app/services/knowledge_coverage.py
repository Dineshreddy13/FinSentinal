from datetime import UTC, datetime

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.repositories.coverage import CoverageRepository
from app.services.entity_resolution import (
    DEFAULT_ENTITY_SEEDS,
    NIFTY50_PROVENANCE_SOURCE,
    NIFTY50_VERIFICATION_DATE,
)


class CompanyCoverageItem(BaseModel):
    """Deterministic knowledge coverage row for one canonical company entity."""

    entity_id: int
    canonical_key: str
    canonical_name: str
    ticker: str | None = None
    sector: str | None = None
    is_active: bool
    alias_count: int
    persisted_news_count: int
    financial_event_count: int
    scored_sentiment_count: int
    indexed_rag_document_count: int
    latest_publication_utc: datetime | None = None
    coverage_status: str  # "sufficient" | "insufficient" | "legacy_inactive"
    coverage_gap_reasons: list[str] = Field(default_factory=list)


class UnresolvedEntityMentionReport(BaseModel):
    """Persisted unresolved or ambiguous mention surfaced in knowledge coverage."""

    mention_text: str
    normalized_mention: str
    resolution_status: str
    candidate_entity_keys: str | None = None
    event_count: int
    sample_event_ids: list[int] = Field(default_factory=list)


class PersistedSourceCoverage(BaseModel):
    """Persisted coverage statistics for one configured ingestion source."""

    source_key: str
    source_name: str
    source_type: str
    feed_url: str
    item_count: int
    earliest_published_utc: datetime | None = None
    latest_published_utc: datetime | None = None
    last_run_status: str | None = None
    last_run_started_utc: datetime | None = None


class CandidateDataSourceEvaluation(BaseModel):
    """Verified technical and legal assessment of a free official Indian data source."""

    source_name: str
    official_owner: str
    endpoint_or_url: str
    access_mechanism: str
    verified_on: str
    http_status_observed: str
    historical_coverage: str
    rate_limit_or_throttling: str
    retention_and_redistribution_terms: str
    decision: str
    decision_rationale: str


CANDIDATE_DATA_SOURCE_EVALUATIONS: tuple[CandidateDataSourceEvaluation, ...] = (
    CandidateDataSourceEvaluation(
        source_name="NSE Official RSS Feeds (Online Announcements & Financial Results)",
        official_owner="National Stock Exchange of India Ltd. (NSE)",
        endpoint_or_url="https://www.nseindia.com/market-data/rss-feeds",
        access_mechanism="Official RSS 2.0 XML",
        verified_on="2026-12-10",
        http_status_observed="200 OK (application/xml; ~203 KB announcements, ~2 KB results)",
        historical_coverage="Rolling latest announcements/results window only (~hours/days)",
        rate_limit_or_throttling="Requires explicit User-Agent and conservative polling",
        retention_and_redistribution_terms=(
            "Restricted per NSE/SEBI educational disclaimers; feed-provided summaries/links only "
            "(zero website/PDF scraping)."
        ),
        decision="active",
        decision_rationale=(
            "Already integrated via OfficialRSSAdapter for incremental academic news."
        ),
    ),
    CandidateDataSourceEvaluation(
        source_name="RBI Official RSS Feeds (Press Releases & Notifications)",
        official_owner="Reserve Bank of India (RBI)",
        endpoint_or_url="https://www.rbi.org.in/Scripts/rss.aspx",
        access_mechanism="Official RSS 2.0 XML",
        verified_on="2026-12-10",
        http_status_observed="200 OK (text/xml; ~72 KB press releases, ~158 KB notifications)",
        historical_coverage="Rolling recent RBI releases and regulatory notifications",
        rate_limit_or_throttling="Conservative rate limiting applied",
        retention_and_redistribution_terms=(
            "Public official central bank press releases and notifications."
        ),
        decision="active",
        decision_rationale=(
            "Already integrated cleanly with high signal for regulatory and banking events."
        ),
    ),
    CandidateDataSourceEvaluation(
        source_name="GDELT 2.0 GKG Incremental Feed",
        official_owner="GDELT Project",
        endpoint_or_url="https://data.gdeltproject.org/gdeltv2/lastupdate.txt",
        access_mechanism="15-minute CSV.ZIP snapshot + MD5 manifest",
        verified_on="2026-12-09",
        http_status_observed="200 OK (with occasional CDN 404 handled by bounded retry)",
        historical_coverage="Current 15-minute latest snapshot only (no bulk historical download)",
        rate_limit_or_throttling="Bounded downloads and conservative request interval",
        retention_and_redistribution_terms=(
            "Open metadata project with URL, organization, and theme attribution."
        ),
        decision="active",
        decision_rationale="Already integrated via GDELTGKGAdapter for global entity discovery.",
    ),
    CandidateDataSourceEvaluation(
        source_name="SEBI Official RSS Feed",
        official_owner="Securities and Exchange Board of India (SEBI)",
        endpoint_or_url="https://www.sebi.gov.in/sebirss.xml",
        access_mechanism="Official RSS 2.0 XML (30 recent circulars, orders, and press releases)",
        verified_on="2026-12-10",
        http_status_observed="200 OK (text/xml, 17,864 bytes, +0530 IST pubDates)",
        historical_coverage="Latest 30 items rolling feed",
        rate_limit_or_throttling="Not published; polite low-frequency polling required",
        retention_and_redistribution_terms=(
            "SEBI Copyright Policy on sebi.gov.in explicitly requires obtaining prior email "
            "permission from SEBI before reproducing SEBI website material."
        ),
        decision="deferred_permission_required",
        decision_rationale=(
            "Technologically clean RSS XML, but deferred from persistence until explicit academic "
            "reproduction permission is obtained from SEBI."
        ),
    ),
    CandidateDataSourceEvaluation(
        source_name="PIB Official RSS Feed (Government of India)",
        official_owner="Press Information Bureau, Ministry of Information & Broadcasting",
        endpoint_or_url="https://pib.gov.in/RssMain.aspx",
        access_mechanism="Official RSS 2.0 XML",
        verified_on="2026-12-10",
        http_status_observed=(
            "200 OK; English feed (Lang=1&Regid=1) returned empty 243-byte channel; "
            "portal-linked Regid=3 redirected to Hindi feed (lang=2&reg=48, 20 items, pubDate=null)"
        ),
        historical_coverage="Latest day only",
        rate_limit_or_throttling="Not published",
        retention_and_redistribution_terms=(
            "Open government terms allow free non-misleading reproduction with prominent "
            "attribution (excluding third-party copyright material)."
        ),
        decision="deferred_unusable_feed",
        decision_rationale=(
            "Permitted copyright terms, but live probe showed empty English RSS channel and "
            "missing RSS pubDate timestamps on redirected Hindi stream."
        ),
    ),
    CandidateDataSourceEvaluation(
        source_name="BSE India Official RSS Feeds",
        official_owner="BSE Limited (Bombay Stock Exchange)",
        endpoint_or_url="https://www.bseindia.com/data/xml/announcements.aspx",
        access_mechanism="Official RSS 2.0 XML (announcements, notices.xml, CorpActionFeed.aspx)",
        verified_on="2026-12-10",
        http_status_observed=(
            "200 OK (~1.38 MB / 4,126 items for announcements; 2 items notices; 90 corp actions "
            "with null pubDates)"
        ),
        historical_coverage="Intraday / latest rolling disclosures",
        rate_limit_or_throttling="Large ~1.4 MB payload per poll",
        retention_and_redistribution_terms=(
            "BSE Copyright Policy restricts automated mass extraction/redistribution without "
            "prior written permission; separate exchange namespace from NSE."
        ),
        decision="deferred_permission_required",
        decision_rationale=(
            "Deferred due to redistribution/mass-extraction limits and cross-exchange "
            "namespace separation rules."
        ),
    ),
    CandidateDataSourceEvaluation(
        source_name="Company Investor Relations (IR) Web Portals",
        official_owner="Individual NIFTY 50 Issuers",
        endpoint_or_url="Individual corporate IR websites",
        access_mechanism="Heterogeneous HTML / PDF portals (no uniform open IR RSS standard)",
        verified_on="2026-12-10",
        http_status_observed="Not probed (HTML scraping prohibited)",
        historical_coverage="Varies by issuer",
        rate_limit_or_throttling="Varies",
        retention_and_redistribution_terms="Individual corporate copyrights; scraping disallowed.",
        decision="disallowed_scraping",
        decision_rationale=(
            "Corporate disclosures already surface via official exchange filing RSS feeds without "
            "per-company website scraping."
        ),
    ),
)


class KnowledgeCoverageReport(BaseModel):
    """Complete deterministic NIFTY 50 & knowledge coverage audit report."""

    generated_at_utc: datetime
    nifty50_provenance_source: str
    nifty50_verification_date: str
    seed_active_equity_count: int
    seed_legacy_inactive_count: int
    seed_regulator_count: int
    db_active_company_count: int
    db_regulator_count: int
    sufficient_coverage_count: int
    insufficient_coverage_count: int
    unresolved_mentions_count: int
    ambiguous_mentions_count: int
    companies: list[CompanyCoverageItem]
    unresolved_mentions: list[UnresolvedEntityMentionReport]
    ambiguous_mentions: list[UnresolvedEntityMentionReport]
    persisted_sources: list[PersistedSourceCoverage]
    candidate_data_sources: list[CandidateDataSourceEvaluation]
    limitations: list[str]


class KnowledgeCoverageService:
    """Computes deterministic entity, news, event, sentiment, and RAG coverage reports."""

    def __init__(
        self,
        settings: Settings | None = None,
        repository: CoverageRepository | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._repo = repository or CoverageRepository()

    def build_coverage_report(self, session: Session) -> KnowledgeCoverageReport:
        """Audit canonical NIFTY 50 companies, persisted sources, and unresolved mentions."""
        raw_rows, active_db_companies, db_regulators = self._repo.load_company_counts(
            session,
            inference_version=self._settings.finbert_inference_version,
        )
        unresolved_raw, ambiguous_raw = self._repo.load_unresolved_and_ambiguous_mentions(session)
        sources_raw = self._repo.load_source_coverage(session)

        company_items: list[CompanyCoverageItem] = []
        sufficient_count = 0
        insufficient_count = 0

        for row in raw_rows:
            ent = row.entity
            gaps: list[str] = []
            if row.news_count == 0:
                gaps.append("no_persisted_news_linked")
            if row.event_count == 0:
                gaps.append("no_persisted_financial_events")
            if row.scored_sentiment_count == 0:
                gaps.append("no_scored_sentiment_segments")
            if row.rag_doc_count == 0:
                gaps.append("no_indexed_rag_documents")

            if not ent.is_active:
                cov_status = "legacy_inactive"
            elif row.event_count > 0 or row.rag_doc_count > 0 or row.news_count > 0:
                cov_status = "sufficient" if not gaps else "partial_or_insufficient"
                if row.event_count > 0 and row.rag_doc_count > 0:
                    cov_status = "sufficient"
                    sufficient_count += 1
                else:
                    cov_status = "insufficient"
                    insufficient_count += 1
            else:
                cov_status = "insufficient"
                insufficient_count += 1

            company_items.append(
                CompanyCoverageItem(
                    entity_id=ent.id,
                    canonical_key=ent.canonical_key,
                    canonical_name=ent.canonical_name,
                    ticker=ent.ticker,
                    sector=ent.sector,
                    is_active=ent.is_active,
                    alias_count=row.alias_count,
                    persisted_news_count=row.news_count,
                    financial_event_count=row.event_count,
                    scored_sentiment_count=row.scored_sentiment_count,
                    indexed_rag_document_count=row.rag_doc_count,
                    latest_publication_utc=row.latest_publication_utc,
                    coverage_status=cov_status,
                    coverage_gap_reasons=gaps,
                )
            )

        seed_active_eq = sum(
            1 for s in DEFAULT_ENTITY_SEEDS if s.entity_type == "company" and s.is_active
        )
        seed_legacy_eq = sum(
            1 for s in DEFAULT_ENTITY_SEEDS if s.entity_type == "company" and not s.is_active
        )
        seed_regs = sum(1 for s in DEFAULT_ENTITY_SEEDS if s.entity_type == "regulator")

        limitations = [
            (
                "Persisted news corpus reflects rolling recent RSS snapshots only "
                f"({sum(s.item_count for s in sources_raw)} items across "
                f"{len(sources_raw)} configured sources), so most NIFTY 50 constituents have "
                "zero coverage until ongoing/historical authorized announcements are ingested."
            ),
            (
                f"{len(unresolved_raw)} distinct unresolved company mention(s) exist in persisted "
                "events for smaller non-NIFTY 50 issuers; FinSentinel intentionally keeps them "
                "unresolved rather than guessing."
            ),
            (
                "SEBI RSS, PIB RSS, and BSE RSS remain deferred until license permissions or "
                "complete English feed metadata are verified."
            ),
        ]

        return KnowledgeCoverageReport(
            generated_at_utc=datetime.now(UTC),
            nifty50_provenance_source=NIFTY50_PROVENANCE_SOURCE,
            nifty50_verification_date=NIFTY50_VERIFICATION_DATE,
            seed_active_equity_count=seed_active_eq,
            seed_legacy_inactive_count=seed_legacy_eq,
            seed_regulator_count=seed_regs,
            db_active_company_count=active_db_companies,
            db_regulator_count=db_regulators,
            sufficient_coverage_count=sufficient_count,
            insufficient_coverage_count=insufficient_count,
            unresolved_mentions_count=len(unresolved_raw),
            ambiguous_mentions_count=len(ambiguous_raw),
            companies=company_items,
            unresolved_mentions=[
                UnresolvedEntityMentionReport(
                    mention_text=u.mention_text,
                    normalized_mention=u.normalized_mention,
                    resolution_status=u.resolution_status,
                    candidate_entity_keys=u.candidate_entity_keys,
                    event_count=u.event_count,
                    sample_event_ids=u.sample_event_ids,
                )
                for u in unresolved_raw
            ],
            ambiguous_mentions=[
                UnresolvedEntityMentionReport(
                    mention_text=a.mention_text,
                    normalized_mention=a.normalized_mention,
                    resolution_status=a.resolution_status,
                    candidate_entity_keys=a.candidate_entity_keys,
                    event_count=a.event_count,
                    sample_event_ids=a.sample_event_ids,
                )
                for a in ambiguous_raw
            ],
            persisted_sources=[
                PersistedSourceCoverage(
                    source_key=s.source_key,
                    source_name=s.source_name,
                    source_type=s.source_type,
                    feed_url=s.feed_url,
                    item_count=s.item_count,
                    earliest_published_utc=s.earliest_published_utc,
                    latest_published_utc=s.latest_published_utc,
                    last_run_status=s.last_run_status,
                    last_run_started_utc=s.last_run_started_utc,
                )
                for s in sources_raw
            ],
            candidate_data_sources=list(CANDIDATE_DATA_SOURCE_EVALUATIONS),
            limitations=limitations,
        )
