from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from app.services.entity_resolution import EntityResolutionStatus, EntityResolver
from app.services.event_extraction import (
    NewsItemForExtraction,
    extract_events_from_news_item,
)
from app.services.event_processing import EventProcessingService
from app.services.event_taxonomy import EventCategory


def _make_item(
    news_item_id: int = 1,
    *,
    title: str,
    summary: str | None = None,
    source_attribution: str = "NSE India",
    source_type: str = "rss",
    published_at_utc: datetime | None = datetime(2026, 12, 9, 10, 0, tzinfo=UTC),
    organizations: list[str] | None = None,
    themes: list[str] | None = None,
) -> NewsItemForExtraction:
    return NewsItemForExtraction(
        news_item_id=news_item_id,
        title=title,
        summary=summary,
        source_attribution=source_attribution,
        source_type=source_type,
        published_at_utc=published_at_utc,
        first_seen_at_utc=datetime(2026, 12, 9, 10, 5, tzinfo=UTC),
        organizations=organizations or [],
        themes=themes or [],
    )


def test_exact_and_normalized_company_aliases_resolve() -> None:
    resolver = EntityResolver.from_seed_specs()

    exact = resolver.resolve_mention("RELIANCE")
    assert exact.resolution_status == EntityResolutionStatus.RESOLVED
    assert exact.canonical_key == "NSE:RELIANCE"

    normalized = resolver.resolve_mention("Larsen and Toubro Ltd.")
    assert normalized.resolution_status == EntityResolutionStatus.RESOLVED
    assert normalized.canonical_key == "NSE:LT"

    # Full name resolves to TCS without falsely triggering ambiguous "Tata"
    matches = resolver.resolve_from_article(
        title="Tata Consultancy Services Limited",
        summary="TCS announced Q3 results.",
        source_attribution="NSE India",
    )
    keys = {m.canonical_key for m in matches if m.canonical_key}
    assert keys == {"NSE:TCS"}
    assert all(m.resolution_status == EntityResolutionStatus.RESOLVED for m in matches)


def test_ambiguous_and_unresolved_company_names_are_marked_for_review() -> None:
    resolver = EntityResolver.from_seed_specs()

    ambig_item = _make_item(
        title="Tata group subsidiary announces acquisition of stake",
        summary="Tata plans acquisition.",
        source_attribution="reuters.com",
        source_type="gkg",
    )
    events = extract_events_from_news_item(ambig_item, resolver)
    assert len(events) == 1
    ev = events[0]
    assert ev.event_category == EventCategory.MERGERS_ACQUISITIONS
    assert ev.resolution_status == EntityResolutionStatus.AMBIGUOUS
    assert ev.needs_review is True
    assert "ambiguous_entity_mention" in (ev.review_reason or "")
    assert ev.entities[0].entity_id is None
    assert set(ev.entities[0].candidate_entity_keys) == {
        "NSE:TATACONSUM",
        "NSE:TATAMOTORS",
        "NSE:TATASTEEL",
        "NSE:TCS",
        "NSE:TMPV",
    }

    unresolved_item = _make_item(
        title="Websol Energy System Limited",
        summary="Websol Energy System Limited informed the Exchange about change in directors.",
        source_attribution="NSE India",
    )
    unresolved_events = extract_events_from_news_item(unresolved_item, resolver)
    assert len(unresolved_events) == 1
    assert unresolved_events[0].resolution_status == EntityResolutionStatus.UNRESOLVED
    assert unresolved_events[0].needs_review is True


def test_multiple_companies_and_multiple_events_in_single_article() -> None:
    resolver = EntityResolver.from_seed_specs()
    item = _make_item(
        title="Reliance Industries and Infosys announce strategic partnership and Q3 results",
        summary=(
            "Infosys and Reliance Industries announced a cloud partnership, "
            "reported strong quarterly results, and approved an interim dividend."
        ),
        source_attribution="businessline.com",
        source_type="gkg",
    )
    events = extract_events_from_news_item(item, resolver)
    categories = {ev.event_category for ev in events}
    assert EventCategory.PRODUCT_BUSINESS_DEVELOPMENTS in categories
    assert EventCategory.EARNINGS_FINANCIAL_RESULTS in categories
    assert EventCategory.CORPORATE_ACTIONS in categories

    for ev in events:
        resolved_keys = {e.canonical_key for e in ev.entities if e.canonical_key}
        assert {"NSE:RELIANCE", "NSE:INFY"}.issubset(resolved_keys)
        assert ev.factual_certainty == "unverified_media_report"


def test_unrecognized_event_types_return_no_fabricated_events() -> None:
    resolver = EntityResolver.from_seed_specs()
    item = _make_item(
        title="Infosys employees host annual city marathon",
        summary="Thousands of runners participated in the Sunday community run.",
        source_attribution="example.com",
        source_type="gkg",
    )
    assert extract_events_from_news_item(item, resolver) == []


def test_duplicate_articles_share_fingerprint_while_distinct_company_events_differ() -> None:
    resolver = EntityResolver.from_seed_specs()
    pub = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)

    dup_a = _make_item(
        news_item_id=10,
        title="Infosys Limited reports Q3 results",
        summary="Infosys posted higher Q3 results and revenue rose 8%.",
        published_at_utc=pub,
        source_attribution="NSE India",
    )
    dup_b = _make_item(
        news_item_id=11,
        title="Infosys Limited posts strong quarterly Q3 results",
        summary="Revenue rose 8% in Q3 results.",
        published_at_utc=pub + timedelta(hours=1),
        source_attribution="moneycontrol.com",
        source_type="gkg",
    )
    distinct_same_company = _make_item(
        news_item_id=12,
        title="Infosys Limited announces resignation of CFO",
        summary="Key managerial personnel change announced.",
        published_at_utc=pub,
        source_attribution="NSE India",
    )

    ev_a = extract_events_from_news_item(dup_a, resolver)[0]
    ev_b = extract_events_from_news_item(dup_b, resolver)[0]
    ev_c = extract_events_from_news_item(distinct_same_company, resolver)[0]

    assert ev_a.event_fingerprint == ev_b.event_fingerprint
    assert ev_a.factual_certainty == "official_regulatory_disclosure"
    assert ev_b.factual_certainty == "unverified_media_report"
    assert ev_c.event_fingerprint != ev_a.event_fingerprint


def test_missing_summary_and_missing_timestamp_are_flagged_honestly() -> None:
    resolver = EntityResolver.from_seed_specs()
    item = _make_item(
        title="SBI faces regulatory penalty notice",
        summary=None,
        published_at_utc=None,
        source_attribution="rbi.org.in",
        source_type="rss",
    )
    events = extract_events_from_news_item(item, resolver)
    assert len(events) == 1
    ev = events[0]
    assert ev.event_date_utc is None
    assert ev.evidence_snippet is None
    assert ev.needs_review is True
    assert "missing_summary" in (ev.review_reason or "")
    assert "missing_publication_timestamp" in (ev.review_reason or "")


class _InMemoryEventRepo:
    """In-memory repository double for testing idempotency, recovery, and version bumps."""

    def __init__(self, items: list[NewsItemForExtraction], *, fail_item_id_once: int | None = None):
        self.items = items
        self.fail_item_id_once = fail_item_id_once
        self._failed_once: set[int] = set()
        self.events_by_fp: dict[str, dict] = {}
        self.evidence: set[tuple[str, int]] = set()
        self.states: dict[int, dict] = {}

    def seed_entities(self, session, seeds):
        return len(seeds), sum(len(s.aliases) for s in seeds)

    def load_entity_aliases(self, session):
        from app.services.entity_resolution import DEFAULT_ENTITY_SEEDS, normalize_entity_text

        records = []
        from app.services.entity_resolution import EntityAliasRecord

        for idx, spec in enumerate(DEFAULT_ENTITY_SEEDS, start=1):
            for alias_text, alias_type, is_ambig in spec.aliases:
                records.append(
                    EntityAliasRecord(
                        entity_id=idx,
                        canonical_key=spec.canonical_key,
                        canonical_name=spec.canonical_name,
                        ticker=spec.ticker,
                        sector=spec.sector,
                        alias_text=alias_text,
                        normalized_alias=normalize_entity_text(alias_text),
                        alias_type=alias_type,
                        is_ambiguous=is_ambig,
                    )
                )
        return records

    def list_pending_news_items(
        self, session, *, extraction_version: str, limit: int = 100, reprocess_all: bool = False
    ):
        result = []
        for item in self.items:
            st = self.states.get(item.news_item_id)
            if (
                reprocess_all
                or st is None
                or st["status"] == "failed"
                or st["extraction_version"] != extraction_version
            ):
                result.append(item)
        return result[:limit]

    def upsert_extracted_event(self, session, *, event, news_item):
        if (
            self.fail_item_id_once == news_item.news_item_id
            and news_item.news_item_id not in self._failed_once
        ):
            self._failed_once.add(news_item.news_item_id)
            raise RuntimeError("Simulated DB error during event upsert")

        fp = event.event_fingerprint
        created = fp not in self.events_by_fp
        if created:
            self.events_by_fp[fp] = {
                "id": len(self.events_by_fp) + 1,
                "category": event.event_category.value,
                "evidence_count": 0,
            }
        self.evidence.add((fp, news_item.news_item_id))
        self.events_by_fp[fp]["evidence_count"] = sum(1 for e_fp, _ in self.evidence if e_fp == fp)
        return self.events_by_fp[fp]["id"], created

    def record_processing_state(
        self,
        session,
        *,
        news_item_id: int,
        extraction_version: str,
        status: str,
        events_extracted_count: int = 0,
        error_type: str | None = None,
        error_message: str | None = None,
    ):
        self.states[news_item_id] = {
            "extraction_version": extraction_version,
            "status": status,
            "events_extracted_count": events_extracted_count,
            "error_type": error_type,
            "error_message": error_message,
        }


class _NoopSession:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def commit(self):
        return None

    @contextmanager
    def begin_nested(self):
        yield


def test_processing_service_handles_idempotency_rollback_recovery_and_version_bump() -> None:
    pub = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
    items = [
        _make_item(
            news_item_id=1,
            title="Reliance Industries Limited reports Q3 results",
            summary="Q3 results showed higher net profit.",
            published_at_utc=pub,
        ),
        _make_item(
            news_item_id=2,
            title="Reliance Industries posts strong quarterly Q3 results",
            summary="Net profit rose in Q3 results.",
            published_at_utc=pub,
            source_attribution="example.com",
            source_type="gkg",
        ),
        _make_item(
            news_item_id=3,
            title="Company marathon update",
            summary="Community sports event.",
            published_at_utc=pub,
        ),
    ]
    repo = _InMemoryEventRepo(items, fail_item_id_once=2)

    svc_v1 = EventProcessingService(
        session_factory=lambda: _NoopSession(),  # type: ignore[arg-type]
        repository=repo,  # type: ignore[arg-type]
        extraction_version="1.0.0",
    )

    # Run 1: item 1 succeeds, item 2 fails & records failed state, item 3 has no_event
    s1 = svc_v1.process_pending_news()
    assert s1.items_examined == 3
    assert s1.items_processed == 1
    assert s1.items_failed == 1
    assert s1.items_no_event == 1
    assert s1.events_created == 1
    assert repo.states[2]["status"] == "failed"

    # Run 2: recovery picks up ONLY failed item 2, merges evidence into same event!
    s2 = svc_v1.process_pending_news()
    assert s2.items_examined == 1
    assert s2.items_processed == 1
    assert s2.items_failed == 0
    assert s2.events_created == 0
    assert s2.events_merged_evidence == 1
    assert len(repo.events_by_fp) == 1
    only_event = next(iter(repo.events_by_fp.values()))
    assert only_event["evidence_count"] == 2

    # Run 3: idempotent no-op when nothing pending
    s3 = svc_v1.process_pending_news()
    assert s3.items_examined == 0

    # Run 4: bump extraction_version -> all 3 items are reprocessed cleanly!
    svc_v2 = EventProcessingService(
        session_factory=lambda: _NoopSession(),  # type: ignore[arg-type]
        repository=repo,  # type: ignore[arg-type]
        extraction_version="1.1.0",
    )
    s4 = svc_v2.process_pending_news()
    assert s4.items_examined == 3
    assert s4.items_processed == 2
    assert s4.items_no_event == 1
