from datetime import UTC, datetime
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.api import dashboard as dashboard_api
from app.api import events as events_api
from app.api import news as news_api
from app.api import sentiment as sentiment_api
from app.core.config import Settings
from app.db.repositories.read_views import (
    NewsRowRecord,
    ResearchReadRepository,
    SentimentRowRecord,
)
from app.db.session import get_db
from app.main import app
from app.services.read_queries import ResearchQueryService


class _StubReadRepository:
    """In-memory stub mirroring ResearchReadRepository return contracts without network or DB."""

    def __init__(self) -> None:
        ts = datetime(2026, 12, 10, 5, 30, tzinfo=UTC)
        self.src_nse = SimpleNamespace(
            id=1,
            source_key="nse_corporate_announcements",
            source_name="NSE Corporate Announcements",
            source_type="rss",
        )
        self.src_rbi = SimpleNamespace(
            id=2,
            source_key="rbi_press_releases",
            source_name="RBI Press Releases",
            source_type="rss",
        )
        self.news_1 = SimpleNamespace(
            id=1,
            source_id=1,
            title="Infosys Limited",
            summary="Infosys Limited reports strong quarterly earnings growth.",
            url="https://example.com/1",
            canonical_url="https://example.com/1",
            source_attribution="NSE Corporate Announcements RSS",
            domain="nsearchives.nseindia.com",
            language="en",
            published_at_utc=ts,
            first_seen_at_utc=ts,
            last_fetched_at_utc=ts,
            ingestion_delay_seconds=12.5,
        )
        self.news_2 = SimpleNamespace(
            id=2,
            source_id=2,
            title="RBI issues regulatory directions for co-operative bank",
            summary="Directions issued under Section 35A of Banking Regulation Act, 1949.",
            url="https://example.com/2",
            canonical_url="https://example.com/2",
            source_attribution="RBI Press Releases RSS",
            domain="rbi.org.in",
            language="en",
            published_at_utc=ts,
            first_seen_at_utc=ts,
            last_fetched_at_utc=ts,
            ingestion_delay_seconds=5.0,
        )
        self.event_1 = SimpleNamespace(
            id=10,
            event_fingerprint="abc123fingerprint",
            taxonomy_version="1.0.0",
            extraction_version="1.0.0",
            event_category="earnings_results",
            headline="Infosys Limited quarterly earnings disclosure",
            event_date_utc=ts,
            first_seen_at_utc=ts,
            last_updated_at_utc=ts,
            extraction_confidence=0.82,
            factual_certainty="official_regulatory_disclosure",
            resolution_status="resolved",
            needs_review=False,
            review_reason=None,
            evidence_count=1,
        )
        self.sent_scored = SimpleNamespace(
            id=101,
            news_item_id=1,
            segment_type="summary_chunk",
            segment_index=0,
            input_hash="hash_sum_1",
            status="scored",
            skip_reason=None,
            predicted_label="positive",
            model_confidence=0.91,
            positive_prob=0.91,
            negative_prob=0.03,
            neutral_prob=0.06,
            model_id="ProsusAI/finbert",
            model_revision="0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031",
            inference_version="1.1.0",
            device="cpu",
            processed_at_utc=ts,
        )
        self.sent_skipped = SimpleNamespace(
            id=102,
            news_item_id=1,
            segment_type="headline",
            segment_index=0,
            input_hash="hash_head_1",
            status="skipped_non_informative",
            skip_reason="company_name_only_title",
            predicted_label="neutral",  # Even if corrupted, service must strip to None!
            model_confidence=0.5,
            positive_prob=0.1,
            negative_prob=0.1,
            neutral_prob=0.8,
            model_id="ProsusAI/finbert",
            model_revision="0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031",
            inference_version="1.1.0",
            device="cpu",
            processed_at_utc=ts,
        )
        self.last_filters: dict[str, object] = {}

    def list_sources(self, session):
        return [self.src_nse, self.src_rbi]

    def get_latest_ingestion_run(self, session):
        run = SimpleNamespace(
            id=5,
            provider_key="rss",
            status="succeeded",
            started_at_utc=self.news_1.first_seen_at_utc,
            finished_at_utc=self.news_1.first_seen_at_utc,
            source_timestamp_utc=self.news_1.published_at_utc,
            ingestion_delay_seconds=5.0,
            items_fetched=2,
            items_inserted=2,
            items_updated=0,
            items_skipped=0,
            error_type=None,
        )
        return run, self.src_rbi

    def count_news_and_events(self, session):
        return 2, 1, 0

    def list_news_paginated(self, session, *, page, page_size, source_key=None, query=None):
        self.last_filters["news"] = {
            "page": page,
            "page_size": page_size,
            "source_key": source_key,
            "query": query,
        }
        rows = [
            NewsRowRecord(item=self.news_1, source=self.src_nse),
            NewsRowRecord(item=self.news_2, source=self.src_rbi),
        ]
        if source_key:
            rows = [r for r in rows if r.source.source_key == source_key]
        return rows, len(rows)

    def get_news_detail(self, session, news_id):
        if news_id == 1:
            return NewsRowRecord(item=self.news_1, source=self.src_nse)
        return None

    def load_entities_for_news_ids(self, session, news_ids):
        return {1: [SimpleNamespace(entity_type="ORGANIZATION", entity_value="Infosys Limited")]}

    def load_sentiment_states_for_news_ids(self, session, news_ids):
        return {
            1: SimpleNamespace(
                status="processed",
                inference_version="1.1.0",
                model_id="ProsusAI/finbert",
                model_revision="0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031",
                segments_scored=1,
                segments_skipped=1,
                processed_at_utc=self.news_1.first_seen_at_utc,
            )
        }

    def load_related_events_for_news(self, session, news_id):
        return [self.event_1] if news_id == 1 else []

    def load_sentiments_for_news(self, session, news_id):
        return [self.sent_scored, self.sent_skipped] if news_id == 1 else []

    def list_event_filter_options(self, session):
        return ["earnings_results"], ["resolved"]

    def list_events_paginated(
        self, session, *, page, page_size, category=None, needs_review=None, resolution_status=None
    ):
        self.last_filters["events"] = {
            "page": page,
            "page_size": page_size,
            "category": category,
            "needs_review": needs_review,
            "resolution_status": resolution_status,
        }
        return [self.event_1], 1

    def get_event_by_id(self, session, event_id):
        return self.event_1 if event_id == 10 else None

    def load_entities_for_events(self, session, event_ids):
        ee = SimpleNamespace(
            id=50,
            event_id=10,
            entity_id=1,
            mention_text="Infosys Limited",
            resolution_status="resolved",
            relationship_role="primary_subject",
            match_method="exact_legal_name",
            candidate_entity_keys="NSE:INFY",
        )
        ent = SimpleNamespace(
            canonical_key="NSE:INFY",
            canonical_name="Infosys Limited",
            ticker="INFY",
            sector="Information Technology",
        )
        return {10: [(ee, ent)]}

    def load_evidences_for_events(self, session, event_ids):
        evi = SimpleNamespace(
            id=60,
            event_id=10,
            news_item_id=1,
            evidence_title="Infosys Limited",
            evidence_snippet="quarterly earnings growth",
            matched_terms="earnings,quarterly",
            source_attribution="NSE Corporate Announcements RSS",
            published_at_utc=self.news_1.published_at_utc,
            extraction_confidence=0.82,
            factual_certainty="official_regulatory_disclosure",
            extracted_at_utc=self.news_1.first_seen_at_utc,
        )
        return {10: [(evi, "https://example.com/1")]}

    def list_sentiment_filter_options(self, session):
        return ["1.1.0", "1.0.0"], ["scored", "skipped_non_informative"]

    def get_sentiment_aggregates(self, session, *, inference_version):
        return (
            [
                ("headline", 1, 0, 1, 0, 0, 0, None),
                ("summary_chunk", 1, 1, 0, 1, 0, 0, 0.91),
            ],
            {"company_name_only_title": 1},
            {"processed": 1},
            ("ProsusAI/finbert", "0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031", "1.1.0"),
        )

    def list_sentiments_paginated(
        self,
        session,
        *,
        page,
        page_size,
        predicted_label=None,
        segment_type=None,
        status=None,
        inference_version=None,
    ):
        self.last_filters["sentiment"] = {
            "page": page,
            "page_size": page_size,
            "predicted_label": predicted_label,
            "segment_type": segment_type,
            "status": status,
            "inference_version": inference_version,
        }
        rows = [
            SentimentRowRecord(
                sentiment=self.sent_scored,
                news_title=self.news_1.title,
                published_at_utc=self.news_1.published_at_utc,
                source_key=self.src_nse.source_key,
                source_name=self.src_nse.source_name,
            ),
            SentimentRowRecord(
                sentiment=self.sent_skipped,
                news_title=self.news_1.title,
                published_at_utc=self.news_1.published_at_utc,
                source_key=self.src_nse.source_key,
                source_name=self.src_nse.source_name,
            ),
        ]
        if status:
            rows = [r for r in rows if r.sentiment.status == status]
        return rows, len(rows)


def _override_deps(stub_repo: _StubReadRepository):
    service = ResearchQueryService(
        repository=stub_repo,  # type: ignore[arg-type]
        settings=Settings(finbert_inference_version="1.1.0"),
    )
    app.dependency_overrides[get_db] = lambda: iter([object()])
    app.dependency_overrides[dashboard_api._get_query_service] = lambda: service
    app.dependency_overrides[news_api._get_query_service] = lambda: service
    app.dependency_overrides[events_api._get_query_service] = lambda: service
    app.dependency_overrides[sentiment_api._get_query_service] = lambda: service


def test_dashboard_summary_endpoint_returns_live_counts_and_eval_boundary() -> None:
    stub = _StubReadRepository()
    _override_deps(stub)
    try:
        client = TestClient(app)
        resp = client.get("/api/v1/dashboard/summary")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    assert body["news_count"] == 2
    assert body["events_count"] == 1
    assert body["sentiment_scored_count"] == 1
    assert body["sentiment_skipped_count"] == 1
    assert body["sentiment_distribution"] == {"positive": 1, "negative": 0, "neutral": 0}
    assert body["evaluation_boundary"]["measured_accuracy"] is None
    assert body["latest_ingestion"]["provider_key"] == "rss"
    assert len(body["recent_news"]) == 2
    assert len(body["recent_events"]) == 1


def test_news_list_detail_filters_and_404() -> None:
    stub = _StubReadRepository()
    _override_deps(stub)
    try:
        client = TestClient(app)
        list_resp = client.get(
            "/api/v1/news?page=1&page_size=10&source=nse_corporate_announcements"
        )
        detail_resp = client.get("/api/v1/news/1")
        missing_resp = client.get("/api/v1/news/9999")
        bad_limit_resp = client.get("/api/v1/news?page_size=200")
    finally:
        app.dependency_overrides.clear()

    assert list_resp.status_code == 200
    list_body = list_resp.json()
    assert list_body["total"] == 1
    assert list_body["items"][0]["source_key"] == "nse_corporate_announcements"
    assert stub.last_filters["news"] == {
        "page": 1,
        "page_size": 10,
        "source_key": "nse_corporate_announcements",
        "query": None,
    }

    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert len(detail["related_events"]) == 1
    sent_by_type = {s["segment_type"]: s for s in detail["sentiments"]}
    assert sent_by_type["summary_chunk"]["predicted_label"] == "positive"
    # Even if corrupted neutral slipped in, service preserves null on skipped segments
    assert sent_by_type["headline"]["status"] == "skipped_non_informative"
    assert sent_by_type["headline"]["predicted_label"] is None
    assert sent_by_type["headline"]["neutral_prob"] is None

    assert missing_resp.status_code == 404
    assert bad_limit_resp.status_code == 422


def test_events_list_detail_filters_and_404() -> None:
    stub = _StubReadRepository()
    _override_deps(stub)
    try:
        client = TestClient(app)
        list_resp = client.get(
            "/api/v1/events?category=earnings_results&needs_review=false&resolution_status=resolved"
        )
        detail_resp = client.get("/api/v1/events/10")
        missing_resp = client.get("/api/v1/events/404")
    finally:
        app.dependency_overrides.clear()

    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1
    assert stub.last_filters["events"] == {
        "page": 1,
        "page_size": 20,
        "category": "earnings_results",
        "needs_review": False,
        "resolution_status": "resolved",
    }

    assert detail_resp.status_code == 200
    ev = detail_resp.json()
    assert ev["event_fingerprint"] == "abc123fingerprint"
    assert ev["entities"][0]["ticker"] == "INFY"
    assert ev["evidences"][0]["matched_terms"] == ["earnings", "quarterly"]
    assert missing_resp.status_code == 404


def test_sentiment_summary_and_paginated_listing_preserve_skipped_states() -> None:
    stub = _StubReadRepository()
    _override_deps(stub)
    try:
        client = TestClient(app)
        summary_resp = client.get("/api/v1/sentiment/summary")
        list_resp = client.get("/api/v1/sentiment?status=skipped_non_informative")
    finally:
        app.dependency_overrides.clear()

    assert summary_resp.status_code == 200
    s_body = summary_resp.json()
    assert s_body["scored_segments"] == 1
    assert s_body["skipped_segments"] == 1
    assert s_body["label_distribution"] == {"positive": 1, "negative": 0, "neutral": 0}
    assert s_body["skip_reasons"] == {"company_name_only_title": 1}
    assert s_body["evaluation_boundary"]["measured_accuracy"] is None

    assert list_resp.status_code == 200
    rows = list_resp.json()["items"]
    assert len(rows) == 1
    assert rows[0]["status"] == "skipped_non_informative"
    assert rows[0]["skip_reason"] == "company_name_only_title"
    assert rows[0]["predicted_label"] is None
    assert rows[0]["model_confidence"] is None


def test_read_endpoints_return_503_when_database_is_unavailable() -> None:
    class _BrokenSession:
        def execute(self, *args, **kwargs):
            raise OperationalError("SELECT 1", {}, Exception("db down"))

    def _broken_db():
        yield _BrokenSession()

    app.dependency_overrides[get_db] = _broken_db
    try:
        client = TestClient(app)
        resp = client.get("/api/v1/news")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 503
    assert "Database unavailable" in resp.json()["detail"]
    assert isinstance(ResearchReadRepository(), ResearchReadRepository)
