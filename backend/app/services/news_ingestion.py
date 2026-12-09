from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.repositories.news import NewsRepository
from app.db.session import SessionLocal
from app.integrations.news.dedup import deduplicate_articles
from app.integrations.news.gdelt_gkg import GDELTGKGAdapter
from app.integrations.news.models import GKGFeedResult, NewsArticle, RSSFeedConfig, RSSFeedResult
from app.integrations.news.rss import OfficialRSSAdapter


class GKGProviderProtocol(Protocol):
    """Protocol for incremental GKG provider."""

    async def fetch_latest_gkg(self, *, max_records: int | None = None) -> GKGFeedResult: ...


class RSSProviderProtocol(Protocol):
    """Protocol for official RSS provider."""

    def list_feeds(self) -> list[RSSFeedConfig]: ...

    async def fetch_feed(self, feed_id: str, *, max_items: int | None = None) -> RSSFeedResult: ...


class IngestionRunSummary(BaseModel):
    """Summary for one source ingestion execution."""

    run_id: int
    source_key: str
    status: str
    items_fetched: int = 0
    items_inserted: int = 0
    items_updated: int = 0
    items_skipped: int = 0
    entities_inserted: int = 0
    source_timestamp_utc: datetime | None = None
    ingestion_delay_seconds: float | None = None
    manifest_refreshed: bool = False
    error_type: str | None = None
    error_message: str | None = None


class NewsIngestionSummary(BaseModel):
    """Aggregated summary across one manual ingestion invocation."""

    started_at_utc: datetime
    finished_at_utc: datetime
    runs: list[IngestionRunSummary]
    total_fetched: int
    total_inserted: int
    total_updated: int
    total_skipped: int
    total_entities_inserted: int
    succeeded_runs: int
    failed_runs: int


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _max_published_at(articles: list[NewsArticle]) -> datetime | None:
    timestamps = [a.published_at_utc for a in articles if a.published_at_utc is not None]
    return max(timestamps) if timestamps else None


class NewsIngestionService:
    """Coordinates GDELT GKG and official NSE/RBI RSS ingestion into PostgreSQL."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session] = SessionLocal,
        gkg_adapter: GKGProviderProtocol | None = None,
        rss_adapter: RSSProviderProtocol | None = None,
        repository: NewsRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings or get_settings()
        self._gkg_adapter = gkg_adapter
        self._rss_adapter = rss_adapter
        self._repo = repository or NewsRepository()

    async def ingest_gkg(self, *, max_records: int | None = None) -> IngestionRunSummary:
        """Ingest only the latest GDELT 2.0 GKG snapshot idempotently."""
        adapter = self._gkg_adapter or GDELTGKGAdapter(self._settings)
        own_adapter = self._gkg_adapter is None
        started = _utc_now()

        with self._session_factory() as session:
            source = self._repo.ensure_source(
                session,
                source_key="gdelt_gkg_v2",
                source_name="GDELT 2.0 GKG",
                source_type="gkg",
                feed_url=self._settings.gdelt_gkg_lastupdate_url,
            )
            checkpoint = self._repo.get_checkpoint(session, source.id)
            cp_manifest_url = checkpoint.last_manifest_url if checkpoint else None
            cp_manifest_md5 = checkpoint.last_manifest_md5 if checkpoint else None
            run = self._repo.create_run(
                session,
                source_id=source.id,
                provider_key="gdelt_gkg_v2",
                started_at_utc=started,
            )
            source_id = source.id
            run_id = run.id
            session.commit()

        try:
            try:
                feed = await adapter.fetch_latest_gkg(max_records=max_records)
            finally:
                if own_adapter and hasattr(adapter, "aclose"):
                    await adapter.aclose()

            fetched_count = len(feed.articles)
            if cp_manifest_url == feed.feed_url and cp_manifest_md5 == feed.md5_actual:
                finished = _utc_now()
                with self._session_factory() as session:
                    db_run = session.get(type(run), run_id)
                    assert db_run is not None
                    self._repo.finish_run(
                        session,
                        db_run,
                        status="succeeded",
                        finished_at_utc=finished,
                        source_timestamp_utc=feed.manifest_timestamp_utc,
                        ingestion_delay_seconds=feed.ingestion_delay_seconds,
                        items_fetched=fetched_count,
                        items_skipped=fetched_count,
                    )
                    session.commit()
                return IngestionRunSummary(
                    run_id=run_id,
                    source_key="gdelt_gkg_v2",
                    status="succeeded",
                    items_fetched=fetched_count,
                    items_skipped=fetched_count,
                    source_timestamp_utc=feed.manifest_timestamp_utc,
                    ingestion_delay_seconds=feed.ingestion_delay_seconds,
                    manifest_refreshed=feed.manifest_refreshed,
                )

            unique_articles, dedup_skipped = deduplicate_articles(feed.articles)
            with self._session_factory() as session:
                with session.begin_nested():
                    batch_res = self._repo.upsert_news_batch(
                        session,
                        source_id=source_id,
                        articles=unique_articles,
                        fetched_at_utc=feed.retrieved_at_utc,
                    )
                latest_pub = _max_published_at(unique_articles) or feed.manifest_timestamp_utc
                self._repo.upsert_checkpoint_success(
                    session,
                    source_id=source_id,
                    run_id=run_id,
                    last_published_at_utc=latest_pub,
                    last_manifest_url=feed.feed_url,
                    last_manifest_md5=feed.md5_actual,
                    updated_at_utc=feed.retrieved_at_utc,
                )
                db_run = session.get(type(run), run_id)
                assert db_run is not None
                total_skipped = dedup_skipped + batch_res.skipped
                self._repo.finish_run(
                    session,
                    db_run,
                    status="succeeded",
                    finished_at_utc=_utc_now(),
                    source_timestamp_utc=feed.manifest_timestamp_utc,
                    ingestion_delay_seconds=feed.ingestion_delay_seconds,
                    items_fetched=fetched_count,
                    items_inserted=batch_res.inserted,
                    items_updated=batch_res.updated,
                    items_skipped=total_skipped,
                )
                session.commit()

            return IngestionRunSummary(
                run_id=run_id,
                source_key="gdelt_gkg_v2",
                status="succeeded",
                items_fetched=fetched_count,
                items_inserted=batch_res.inserted,
                items_updated=batch_res.updated,
                items_skipped=total_skipped,
                entities_inserted=batch_res.entities_inserted,
                source_timestamp_utc=feed.manifest_timestamp_utc,
                ingestion_delay_seconds=feed.ingestion_delay_seconds,
                manifest_refreshed=feed.manifest_refreshed,
            )
        except Exception as exc:
            err_type = type(exc).__name__
            err_msg = str(exc)[:1000]
            with self._session_factory() as session:
                db_run = session.get(type(run), run_id)
                if db_run is not None:
                    self._repo.finish_run(
                        session,
                        db_run,
                        status="failed",
                        finished_at_utc=_utc_now(),
                        error_type=err_type,
                        error_message=err_msg,
                    )
                self._repo.record_checkpoint_error(
                    session,
                    source_id=source_id,
                    error_message=f"{err_type}: {err_msg}",
                )
                session.commit()

            return IngestionRunSummary(
                run_id=run_id,
                source_key="gdelt_gkg_v2",
                status="failed",
                error_type=err_type,
                error_message=err_msg,
            )

    async def ingest_rss_feed(
        self,
        feed_cfg: RSSFeedConfig,
        *,
        rss_adapter: RSSProviderProtocol,
        max_items: int | None = None,
    ) -> IngestionRunSummary:
        """Incrementally ingest one official RSS feed using its checkpoint."""
        started = _utc_now()
        with self._session_factory() as session:
            source = self._repo.ensure_source(
                session,
                source_key=feed_cfg.feed_id,
                source_name=feed_cfg.source_name,
                source_type="rss",
                feed_url=feed_cfg.feed_url,
                directory_url=feed_cfg.directory_url,
            )
            checkpoint = self._repo.get_checkpoint(session, source.id)
            cp_last_pub = checkpoint.last_published_at_utc if checkpoint else None
            cp_last_ext = checkpoint.last_external_id if checkpoint else None
            run = self._repo.create_run(
                session,
                source_id=source.id,
                provider_key=feed_cfg.feed_id,
                started_at_utc=started,
            )
            source_id = source.id
            run_id = run.id
            session.commit()

        try:
            feed_res = await rss_adapter.fetch_feed(feed_cfg.feed_id, max_items=max_items)
            fetched_count = len(feed_res.articles)

            incremental_items: list[NewsArticle] = []
            skipped_by_checkpoint = 0
            for article in feed_res.articles:
                if cp_last_pub is not None and article.published_at_utc is not None:
                    if article.published_at_utc < cp_last_pub:
                        skipped_by_checkpoint += 1
                        continue
                    if (
                        article.published_at_utc == cp_last_pub
                        and cp_last_ext is not None
                        and article.stable_id == cp_last_ext
                    ):
                        skipped_by_checkpoint += 1
                        continue
                incremental_items.append(article)

            unique_articles, dedup_skipped = deduplicate_articles(incremental_items)
            latest_pub = _max_published_at(feed_res.articles)
            delay_seconds = (
                round(max(0.0, (feed_res.retrieved_at_utc - latest_pub).total_seconds()), 2)
                if latest_pub is not None
                else None
            )

            with self._session_factory() as session:
                with session.begin_nested():
                    batch_res = self._repo.upsert_news_batch(
                        session,
                        source_id=source_id,
                        articles=unique_articles,
                        fetched_at_utc=feed_res.retrieved_at_utc,
                    )

                newest_article = max(
                    (a for a in feed_res.articles if a.published_at_utc is not None),
                    key=lambda a: a.published_at_utc,  # type: ignore[arg-type,return-value]
                    default=feed_res.articles[0] if feed_res.articles else None,
                )
                self._repo.upsert_checkpoint_success(
                    session,
                    source_id=source_id,
                    run_id=run_id,
                    last_published_at_utc=latest_pub,
                    last_external_id=newest_article.stable_id if newest_article else None,
                    last_canonical_url=newest_article.canonical_url if newest_article else None,
                    updated_at_utc=feed_res.retrieved_at_utc,
                )
                db_run = session.get(type(run), run_id)
                assert db_run is not None
                total_skipped = skipped_by_checkpoint + dedup_skipped + batch_res.skipped
                self._repo.finish_run(
                    session,
                    db_run,
                    status="succeeded",
                    finished_at_utc=_utc_now(),
                    source_timestamp_utc=latest_pub,
                    ingestion_delay_seconds=delay_seconds,
                    items_fetched=fetched_count,
                    items_inserted=batch_res.inserted,
                    items_updated=batch_res.updated,
                    items_skipped=total_skipped,
                )
                session.commit()

            return IngestionRunSummary(
                run_id=run_id,
                source_key=feed_cfg.feed_id,
                status="succeeded",
                items_fetched=fetched_count,
                items_inserted=batch_res.inserted,
                items_updated=batch_res.updated,
                items_skipped=total_skipped,
                entities_inserted=batch_res.entities_inserted,
                source_timestamp_utc=latest_pub,
                ingestion_delay_seconds=delay_seconds,
            )
        except Exception as exc:
            err_type = type(exc).__name__
            err_msg = str(exc)[:1000]
            with self._session_factory() as session:
                db_run = session.get(type(run), run_id)
                if db_run is not None:
                    self._repo.finish_run(
                        session,
                        db_run,
                        status="failed",
                        finished_at_utc=_utc_now(),
                        error_type=err_type,
                        error_message=err_msg,
                    )
                self._repo.record_checkpoint_error(
                    session,
                    source_id=source_id,
                    error_message=f"{err_type}: {err_msg}",
                )
                session.commit()

            return IngestionRunSummary(
                run_id=run_id,
                source_key=feed_cfg.feed_id,
                status="failed",
                error_type=err_type,
                error_message=err_msg,
            )

    async def ingest_rss(
        self,
        *,
        feed_ids: list[str] | None = None,
        max_items_per_feed: int | None = None,
    ) -> list[IngestionRunSummary]:
        """Ingest configured official NSE/RBI RSS feeds."""
        adapter = self._rss_adapter or OfficialRSSAdapter(self._settings)
        own_adapter = self._rss_adapter is None
        try:
            feeds = adapter.list_feeds()
            if feed_ids is not None:
                wanted = set(feed_ids)
                feeds = [f for f in feeds if f.feed_id in wanted]
            summaries: list[IngestionRunSummary] = []
            for feed_cfg in feeds:
                summaries.append(
                    await self.ingest_rss_feed(
                        feed_cfg,
                        rss_adapter=adapter,
                        max_items=max_items_per_feed,
                    )
                )
            return summaries
        finally:
            if own_adapter and hasattr(adapter, "aclose"):
                await adapter.aclose()

    async def ingest_all(
        self,
        *,
        include_gkg: bool = True,
        include_rss: bool = True,
        rss_feed_ids: list[str] | None = None,
        gkg_max_records: int | None = None,
        rss_max_items_per_feed: int | None = None,
    ) -> NewsIngestionSummary:
        """Run configured news ingestion providers and return an aggregated summary."""
        started = _utc_now()
        runs: list[IngestionRunSummary] = []

        if include_gkg:
            runs.append(await self.ingest_gkg(max_records=gkg_max_records))
        if include_rss:
            runs.extend(
                await self.ingest_rss(
                    feed_ids=rss_feed_ids,
                    max_items_per_feed=rss_max_items_per_feed,
                )
            )

        finished = _utc_now()
        return NewsIngestionSummary(
            started_at_utc=started,
            finished_at_utc=finished,
            runs=runs,
            total_fetched=sum(r.items_fetched for r in runs),
            total_inserted=sum(r.items_inserted for r in runs),
            total_updated=sum(r.items_updated for r in runs),
            total_skipped=sum(r.items_skipped for r in runs),
            total_entities_inserted=sum(r.entities_inserted for r in runs),
            succeeded_runs=sum(1 for r in runs if r.status == "succeeded"),
            failed_runs=sum(1 for r in runs if r.status != "succeeded"),
        )
