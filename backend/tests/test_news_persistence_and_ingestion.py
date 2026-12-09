import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from sqlalchemy.dialects import postgresql

from app.db.models import IngestionCheckpoint, IngestionRun, NewsSource
from app.db.repositories.news import BatchUpsertResult, NewsRepository
from app.integrations.common import ProviderClientError
from app.integrations.news.models import (
    GKGFeedResult,
    GKGTone,
    NewsArticle,
    RSSFeedConfig,
    RSSFeedResult,
)
from app.services.news_ingestion import NewsIngestionService


class _FakeSession:
    """Minimal mocked SQLAlchemy Session capturing executed statements."""

    def __init__(self, *, existing_stable: set[str] | None = None) -> None:
        self.statements: list[object] = []
        self.existing_stable = existing_stable or set()
        self.added: list[object] = []
        self.committed = False
        self.rolled_back = False

    def execute(self, stmt):
        self.statements.append(stmt)
        sql = str(stmt.compile(dialect=postgresql.dialect()))

        class _Result:
            def __init__(self, rows, rowcount=0):
                self._rows = rows
                self.rowcount = rowcount

            def scalars(self):
                return iter(self._rows)

            def scalar_one(self):
                return self._rows[0]

            def scalar_one_or_none(self):
                return self._rows[0] if self._rows else None

            def all(self):
                return self._rows

        if "FROM news_items" in sql and "source_id !=" in sql:
            return _Result([])
        if "FROM news_items" in sql and "stable_id IN" in sql:
            return _Result(list(self.existing_stable))
        if "INSERT INTO news_items" in sql:
            # Return (id, stable_id) tuples for each value row
            return _Result([(101, "s1"), (102, "s2")])
        if "INSERT INTO news_item_entities" in sql:
            return _Result([], rowcount=2)
        if "INSERT INTO news_sources" in sql:
            return _Result([1])
        return _Result([])

    def get(self, model, pk):
        return SimpleNamespace(id=pk)

    def add(self, obj):
        self.added.append(obj)

    def flush(self):
        return None

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    @contextmanager
    def begin_nested(self):
        yield


def test_repository_upsert_builds_coalesce_upsert_and_prevents_inbatch_duplicates() -> None:
    repo = NewsRepository()
    session = _FakeSession(existing_stable={"s1"})
    now = datetime(2026, 12, 9, 17, 0, tzinfo=UTC)

    a1 = NewsArticle(
        title="Item 1",
        url="https://example.com/1",
        canonical_url="https://example.com/1",
        stable_id="s1",
        external_id="ext-1",
        summary=None,
        source_name="NSE India",
        feed_id="nse_corporate_announcements",
        organizations=["Infosys"],
        themes=["ECON_STOCKMARKET"],
        tone=GKGTone(tone=1.2, positive_score=2.5, negative_score=1.3, polarity=3.8),
        published_at_utc=now - timedelta(minutes=5),
    )
    a1_dup = a1.model_copy()
    a2 = NewsArticle(
        title="Item 2",
        url="https://example.com/2",
        canonical_url="https://example.com/2",
        stable_id="s2",
        external_id="ext-2",
        source_name="NSE India",
        feed_id="nse_corporate_announcements",
        published_at_utc=now - timedelta(minutes=2),
    )

    res = repo.upsert_news_batch(
        session,  # type: ignore[arg-type]
        source_id=1,
        articles=[a1, a1_dup, a2],
        fetched_at_utc=now,
    )
    assert res.inserted == 1
    assert res.updated == 1
    assert res.skipped == 1
    assert res.entities_inserted == 2

    compiled_sql = "\n".join(
        str(s.compile(dialect=postgresql.dialect())) for s in session.statements
    )
    assert "ON CONFLICT (stable_id) DO UPDATE" in compiled_sql
    assert "coalesce(excluded.summary, news_items.summary)" in compiled_sql.lower()
    assert "first_seen_at_utc = news_items.first_seen_at_utc" in compiled_sql.lower()
    assert "ON CONFLICT (news_item_id, entity_type, entity_value) DO NOTHING" in compiled_sql


class _InMemoryNewsRepo:
    """In-memory repository double simulating PostgreSQL idempotency and checkpoints."""

    def __init__(self, *, fail_source_once: str | None = None) -> None:
        self.sources: dict[str, NewsSource] = {}
        self.items_by_stable: dict[str, dict] = {}
        self.entities: set[tuple[str, str, str]] = set()
        self.runs: dict[int, IngestionRun] = {}
        self.checkpoints: dict[int, IngestionCheckpoint] = {}
        self._next_source_id = 1
        self._next_run_id = 1
        self.fail_source_once = fail_source_once
        self._failed_already: set[str] = set()

    def ensure_source(
        self,
        session,
        *,
        source_key,
        source_name,
        source_type,
        feed_url,
        directory_url=None,
    ):
        if source_key not in self.sources:
            src = NewsSource(
                id=self._next_source_id,
                source_key=source_key,
                source_name=source_name,
                source_type=source_type,
                feed_url=feed_url,
                directory_url=directory_url,
            )
            self._next_source_id += 1
            self.sources[source_key] = src
        return self.sources[source_key]

    def get_checkpoint(self, session, source_id: int):
        return self.checkpoints.get(source_id)

    def create_run(self, session, *, source_id, provider_key, started_at_utc=None):
        run = IngestionRun(
            id=self._next_run_id,
            source_id=source_id,
            provider_key=provider_key,
            status="running",
            started_at_utc=started_at_utc or datetime.now(UTC),
            items_fetched=0,
            items_inserted=0,
            items_updated=0,
            items_skipped=0,
        )
        self._next_run_id += 1
        self.runs[run.id] = run
        session._runs[run.id] = run
        return run

    def finish_run(self, session, run, **kwargs):
        for k, v in kwargs.items():
            setattr(run, k, v)
        return run

    def upsert_news_batch(
        self,
        session,
        *,
        source_id,
        articles,
        fetched_at_utc=None,
        batch_size=100,
    ):
        src_key = next(k for k, s in self.sources.items() if s.id == source_id)
        if self.fail_source_once == src_key and src_key not in self._failed_already:
            self._failed_already.add(src_key)
            raise RuntimeError("Simulated transient DB batch failure")

        inserted = 0
        updated = 0
        skipped = 0
        ent_added = 0
        for a in articles:
            stable = a.stable_id or a.url
            # Cross-source canonical check
            if any(
                row["canonical_url"] == a.canonical_url and row["source_id"] != source_id
                for row in self.items_by_stable.values()
            ):
                skipped += 1
                continue
            if stable in self.items_by_stable:
                existing = self.items_by_stable[stable]
                existing["summary"] = a.summary if a.summary is not None else existing["summary"]
                existing["last_fetched_at_utc"] = fetched_at_utc
                updated += 1
            else:
                self.items_by_stable[stable] = {
                    "source_id": source_id,
                    "canonical_url": a.canonical_url,
                    "title": a.title,
                    "summary": a.summary,
                    "first_seen_at_utc": fetched_at_utc,
                    "last_fetched_at_utc": fetched_at_utc,
                }
                inserted += 1
            for org in a.organizations:
                if (stable, "organization", org) not in self.entities:
                    self.entities.add((stable, "organization", org))
                    ent_added += 1
            for th in a.themes:
                if (stable, "theme", th) not in self.entities:
                    self.entities.add((stable, "theme", th))
                    ent_added += 1
        return BatchUpsertResult(
            inserted=inserted,
            updated=updated,
            skipped=skipped,
            entities_inserted=ent_added,
        )

    def upsert_checkpoint_success(self, session, *, source_id, run_id, **kwargs):
        cp = self.checkpoints.get(source_id) or IngestionCheckpoint(
            id=source_id, source_id=source_id, updated_at_utc=datetime.now(UTC)
        )
        cp.last_successful_run_id = run_id
        for field in (
            "last_published_at_utc",
            "last_external_id",
            "last_canonical_url",
            "last_manifest_url",
            "last_manifest_md5",
        ):
            val = kwargs.get(field)
            if val is not None:
                setattr(cp, field, val)
        cp.last_error_at_utc = None
        cp.last_error_message = None
        self.checkpoints[source_id] = cp
        return cp

    def record_checkpoint_error(self, session, *, source_id, error_message, error_at_utc=None):
        cp = self.checkpoints.get(source_id) or IngestionCheckpoint(
            id=source_id, source_id=source_id, updated_at_utc=datetime.now(UTC)
        )
        cp.last_error_at_utc = error_at_utc or datetime.now(UTC)
        cp.last_error_message = error_message
        self.checkpoints[source_id] = cp
        return cp


class _MemorySession:
    def __init__(self, runs: dict[int, IngestionRun]) -> None:
        self._runs = runs

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, model, pk):
        return self._runs.get(pk)

    def commit(self):
        return None

    @contextmanager
    def begin_nested(self):
        yield


def test_ingestion_service_is_idempotent_and_recovers_failed_batches() -> None:
    t0 = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)
    t1 = t0 + timedelta(minutes=10)

    gkg_article = NewsArticle(
        title="Reliance Expansion",
        url="https://example.com/rel",
        canonical_url="https://example.com/rel",
        stable_id="gkg-1",
        external_id="20261209150000-0",
        organizations=["Reliance Industries"],
        themes=["ECON_STOCKMARKET"],
        published_at_utc=t0,
    )
    rss_old = NewsArticle(
        title="Old RBI Release",
        url="https://rbi.org.in/pr/1",
        canonical_url="https://rbi.org.in/pr/1",
        stable_id="rbi-1",
        summary="Original summary",
        source_name="Reserve Bank of India",
        feed_id="rbi_press_releases",
        published_at_utc=t0,
    )
    rss_new = NewsArticle(
        title="New RBI Release",
        url="https://rbi.org.in/pr/2",
        canonical_url="https://rbi.org.in/pr/2",
        stable_id="rbi-2",
        summary="New summary",
        source_name="Reserve Bank of India",
        feed_id="rbi_press_releases",
        published_at_utc=t1,
    )

    class _MockGKG:
        async def fetch_latest_gkg(self, *, max_records=None):
            return GKGFeedResult(
                feed_url="https://data.gdeltproject.org/gdeltv2/20261209150000.gkg.csv.zip",
                md5_expected="abc" * 10 + "ab",
                md5_actual="abc" * 10 + "ab",
                downloaded_bytes=1200,
                total_rows_parsed=1,
                articles=[gkg_article],
                manifest_timestamp_utc=t0,
                manifest_refreshed=True,
                ingestion_delay_seconds=30.0,
                retrieved_at_utc=t0 + timedelta(seconds=30),
            )

    class _MockRSS:
        def __init__(self) -> None:
            self.items = [rss_old]

        def list_feeds(self):
            return [
                RSSFeedConfig(
                    feed_id="rbi_press_releases",
                    source_name="Reserve Bank of India",
                    directory_url="https://www.rbi.org.in/Scripts/rss.aspx",
                    feed_url="https://rbi.org.in/pressreleases_rss.xml",
                )
            ]

        async def fetch_feed(self, feed_id: str, *, max_items=None):
            return RSSFeedResult(
                feed_id=feed_id,
                source_name="Reserve Bank of India",
                feed_url="https://rbi.org.in/pressreleases_rss.xml",
                articles=list(self.items),
                total_returned=len(self.items),
                is_empty=False,
                retrieved_at_utc=t1 + timedelta(seconds=15),
            )

    repo = _InMemoryNewsRepo(fail_source_once="rbi_press_releases")
    rss_mock = _MockRSS()
    service = NewsIngestionService(
        session_factory=lambda: _MemorySession(repo.runs),  # type: ignore[arg-type]
        gkg_adapter=_MockGKG(),
        rss_adapter=rss_mock,
        repository=repo,  # type: ignore[arg-type]
    )

    # Run 1: GKG succeeds, RBI batch fails -> checkpoint for RBI must not advance
    summary1 = asyncio.run(service.ingest_all())
    assert summary1.succeeded_runs == 1
    assert summary1.failed_runs == 1
    assert summary1.total_inserted == 1
    assert summary1.runs[0].manifest_refreshed is True

    rbi_src = repo.sources["rbi_press_releases"]
    rbi_cp = repo.checkpoints[rbi_src.id]
    assert rbi_cp.last_published_at_utc is None
    assert "Simulated transient DB batch failure" in (rbi_cp.last_error_message or "")

    # Run 2: Recovery! GKG same manifest -> skipped idempotently; RBI recovers and inserts rss_old
    summary2 = asyncio.run(service.ingest_all())
    assert summary2.succeeded_runs == 2
    assert summary2.failed_runs == 0
    assert summary2.runs[0].items_inserted == 0
    assert summary2.runs[0].items_skipped == 1
    assert summary2.runs[1].items_inserted == 1
    assert repo.checkpoints[rbi_src.id].last_published_at_utc == t0
    assert repo.checkpoints[rbi_src.id].last_error_message is None

    # Run 3: RSS returns [rss_old, rss_new] -> rss_old skipped by checkpoint, rss_new inserted!
    rss_mock.items = [rss_old, rss_new]
    summary3 = asyncio.run(service.ingest_all(include_gkg=False))
    assert summary3.runs[0].items_fetched == 2
    assert summary3.runs[0].items_inserted == 1
    assert summary3.runs[0].items_skipped == 1
    assert repo.checkpoints[rbi_src.id].last_published_at_utc == t1


def test_ingestion_service_handles_gkg_provider_404_gracefully() -> None:
    class _FailingGKG:
        async def fetch_latest_gkg(self, *, max_records=None):
            raise ProviderClientError("GDELT GKG rejected request with HTTP 404")

    repo = _InMemoryNewsRepo()
    service = NewsIngestionService(
        session_factory=lambda: _MemorySession(repo.runs),  # type: ignore[arg-type]
        gkg_adapter=_FailingGKG(),
        repository=repo,  # type: ignore[arg-type]
    )
    summary = asyncio.run(service.ingest_all(include_rss=False))
    assert summary.failed_runs == 1
    assert summary.runs[0].status == "failed"
    assert summary.runs[0].error_type == "ProviderClientError"
