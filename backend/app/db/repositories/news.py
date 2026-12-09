from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import (
    IngestionCheckpoint,
    IngestionRun,
    NewsItem,
    NewsItemEntity,
    NewsSource,
)
from app.integrations.news.dedup import canonicalize_url, compute_stable_article_id
from app.integrations.news.models import NewsArticle


@dataclass(frozen=True, slots=True)
class BatchUpsertResult:
    """Counts returned after persisting a batch of normalized news items."""

    inserted: int
    updated: int
    skipped: int
    entities_inserted: int


def _utc_now() -> datetime:
    return datetime.now(UTC)


class NewsRepository:
    """PostgreSQL repository for news sources, items, entities, runs, and checkpoints."""

    def ensure_source(
        self,
        session: Session,
        *,
        source_key: str,
        source_name: str,
        source_type: str,
        feed_url: str,
        directory_url: str | None = None,
    ) -> NewsSource:
        """Create or update a registered news source and return the persisted row."""
        now = _utc_now()
        stmt = (
            pg_insert(NewsSource)
            .values(
                source_key=source_key,
                source_name=source_name,
                source_type=source_type,
                feed_url=feed_url,
                directory_url=directory_url,
                is_active=True,
                created_at_utc=now,
                updated_at_utc=now,
            )
            .on_conflict_do_update(
                index_elements=[NewsSource.source_key],
                set_={
                    "source_name": source_name,
                    "source_type": source_type,
                    "feed_url": feed_url,
                    "directory_url": func.coalesce(directory_url, NewsSource.directory_url),
                    "updated_at_utc": now,
                },
            )
            .returning(NewsSource.id)
        )
        source_id = session.execute(stmt).scalar_one()
        return session.get(NewsSource, source_id)  # type: ignore[return-value]

    def get_checkpoint(self, session: Session, source_id: int) -> IngestionCheckpoint | None:
        """Return the current ingestion checkpoint for a source, if any."""
        stmt = select(IngestionCheckpoint).where(IngestionCheckpoint.source_id == source_id)
        return session.execute(stmt).scalar_one_or_none()

    def create_run(
        self,
        session: Session,
        *,
        source_id: int | None,
        provider_key: str,
        started_at_utc: datetime | None = None,
    ) -> IngestionRun:
        """Create and flush a new ingestion run audit row."""
        run = IngestionRun(
            source_id=source_id,
            provider_key=provider_key,
            status="running",
            started_at_utc=started_at_utc or _utc_now(),
        )
        session.add(run)
        session.flush()
        return run

    def finish_run(
        self,
        session: Session,
        run: IngestionRun,
        *,
        status: str,
        finished_at_utc: datetime | None = None,
        source_timestamp_utc: datetime | None = None,
        ingestion_delay_seconds: float | None = None,
        items_fetched: int = 0,
        items_inserted: int = 0,
        items_updated: int = 0,
        items_skipped: int = 0,
        error_type: str | None = None,
        error_message: str | None = None,
    ) -> IngestionRun:
        """Update an ingestion run with final status, counts, and error details."""
        run.status = status
        run.finished_at_utc = finished_at_utc or _utc_now()
        run.source_timestamp_utc = source_timestamp_utc
        run.ingestion_delay_seconds = ingestion_delay_seconds
        run.items_fetched = items_fetched
        run.items_inserted = items_inserted
        run.items_updated = items_updated
        run.items_skipped = items_skipped
        run.error_type = error_type
        run.error_message = error_message
        session.flush()
        return run

    def upsert_news_batch(
        self,
        session: Session,
        *,
        source_id: int,
        articles: Sequence[NewsArticle],
        fetched_at_utc: datetime | None = None,
        batch_size: int = 100,
    ) -> BatchUpsertResult:
        """Persist a batch of articles idempotently, preserving existing non-null fields."""
        if not articles:
            return BatchUpsertResult(inserted=0, updated=0, skipped=0, entities_inserted=0)

        now = fetched_at_utc or _utc_now()
        prepared: list[tuple[NewsArticle, str, str, float | None]] = []
        seen_stable: set[str] = set()
        seen_external: set[str] = set()
        skipped = 0

        for article in articles:
            canonical = article.canonical_url or canonicalize_url(article.url)
            stable = article.stable_id or compute_stable_article_id(
                canonical_url=canonical,
                title=article.title,
                source_timestamp_raw=article.source_timestamp_raw,
                feed_id=article.feed_id,
                upstream_id=article.external_id,
            )
            if stable in seen_stable:
                skipped += 1
                continue
            if article.external_id and article.external_id in seen_external:
                skipped += 1
                continue

            seen_stable.add(stable)
            if article.external_id:
                seen_external.add(article.external_id)

            delay = (
                round(max(0.0, (now - article.published_at_utc).total_seconds()), 2)
                if article.published_at_utc is not None
                else None
            )
            prepared.append((article, canonical, stable, delay))

        # Check cross-source canonical_url collisions so different feeds do not duplicate
        # identical external articles, while preserving same-source generic portal filings.
        candidate_urls = {canonical for _, canonical, _, _ in prepared if canonical}
        cross_source_urls: set[str] = set()
        if candidate_urls:
            existing_cross = session.execute(
                select(NewsItem.canonical_url).where(
                    NewsItem.canonical_url.in_(candidate_urls),
                    NewsItem.source_id != source_id,
                )
            ).scalars()
            cross_source_urls = set(existing_cross)

        filtered: list[tuple[NewsArticle, str, str, float | None]] = []
        for item in prepared:
            _, canonical, _, _ = item
            if canonical in cross_source_urls:
                skipped += 1
                continue
            filtered.append(item)

        total_inserted = 0
        total_updated = 0
        total_entities = 0

        for offset in range(0, len(filtered), batch_size):
            chunk = filtered[offset : offset + batch_size]
            if not chunk:
                continue

            chunk_stable_ids = [stable for _, _, stable, _ in chunk]
            existing_stable = set(
                session.execute(
                    select(NewsItem.stable_id).where(NewsItem.stable_id.in_(chunk_stable_ids))
                ).scalars()
            )

            rows = []
            entities_by_stable: dict[str, list[tuple[str, str]]] = {}
            for article, canonical, stable, delay in chunk:
                attribution = (
                    article.source_name or article.domain or article.feed_id or "Unknown"
                )[:255]
                rows.append(
                    {
                        "source_id": source_id,
                        "external_id": article.external_id,
                        "stable_id": stable,
                        "url": article.url,
                        "canonical_url": canonical,
                        "title": article.title or article.url,
                        "summary": article.summary,
                        "source_attribution": attribution,
                        "domain": article.domain,
                        "language": article.language,
                        "source_country": article.source_country,
                        "published_at_utc": article.published_at_utc,
                        "source_timestamp_raw": article.source_timestamp_raw,
                        "first_seen_at_utc": now,
                        "last_fetched_at_utc": now,
                        "tone": article.tone.tone if article.tone else None,
                        "tone_positive": article.tone.positive_score if article.tone else None,
                        "tone_negative": article.tone.negative_score if article.tone else None,
                        "tone_polarity": article.tone.polarity if article.tone else None,
                        "ingestion_delay_seconds": delay,
                    }
                )
                ent_list: list[tuple[str, str]] = []
                for org in article.organizations:
                    if org.strip():
                        ent_list.append(("organization", org.strip()[:512]))
                for theme in article.themes:
                    if theme.strip():
                        ent_list.append(("theme", theme.strip()[:512]))
                if ent_list:
                    entities_by_stable[stable] = ent_list

            stmt = pg_insert(NewsItem).values(rows)
            upsert_stmt = stmt.on_conflict_do_update(
                index_elements=[NewsItem.stable_id],
                set_={
                    "external_id": func.coalesce(stmt.excluded.external_id, NewsItem.external_id),
                    "url": stmt.excluded.url,
                    "canonical_url": stmt.excluded.canonical_url,
                    "title": stmt.excluded.title,
                    "summary": func.coalesce(stmt.excluded.summary, NewsItem.summary),
                    "source_attribution": stmt.excluded.source_attribution,
                    "domain": func.coalesce(stmt.excluded.domain, NewsItem.domain),
                    "language": func.coalesce(stmt.excluded.language, NewsItem.language),
                    "source_country": func.coalesce(
                        stmt.excluded.source_country, NewsItem.source_country
                    ),
                    "published_at_utc": func.coalesce(
                        stmt.excluded.published_at_utc, NewsItem.published_at_utc
                    ),
                    "source_timestamp_raw": func.coalesce(
                        stmt.excluded.source_timestamp_raw, NewsItem.source_timestamp_raw
                    ),
                    "first_seen_at_utc": NewsItem.first_seen_at_utc,
                    "last_fetched_at_utc": stmt.excluded.last_fetched_at_utc,
                    "tone": func.coalesce(stmt.excluded.tone, NewsItem.tone),
                    "tone_positive": func.coalesce(
                        stmt.excluded.tone_positive, NewsItem.tone_positive
                    ),
                    "tone_negative": func.coalesce(
                        stmt.excluded.tone_negative, NewsItem.tone_negative
                    ),
                    "tone_polarity": func.coalesce(
                        stmt.excluded.tone_polarity, NewsItem.tone_polarity
                    ),
                    "ingestion_delay_seconds": func.coalesce(
                        stmt.excluded.ingestion_delay_seconds, NewsItem.ingestion_delay_seconds
                    ),
                },
            ).returning(NewsItem.id, NewsItem.stable_id)

            returned_rows = session.execute(upsert_stmt).all()
            id_by_stable = {stable_val: item_id for item_id, stable_val in returned_rows}

            chunk_updated = sum(1 for s in chunk_stable_ids if s in existing_stable)
            chunk_inserted = len(chunk_stable_ids) - chunk_updated
            total_inserted += chunk_inserted
            total_updated += chunk_updated

            entity_rows: list[dict[str, object]] = []
            seen_entity_keys: set[tuple[int, str, str]] = set()
            for stable, ent_list in entities_by_stable.items():
                item_id = id_by_stable.get(stable)
                if item_id is None:
                    continue
                for ent_type, ent_value in ent_list:
                    key = (item_id, ent_type, ent_value)
                    if key in seen_entity_keys:
                        continue
                    seen_entity_keys.add(key)
                    entity_rows.append(
                        {
                            "news_item_id": item_id,
                            "entity_type": ent_type,
                            "entity_value": ent_value,
                            "created_at_utc": now,
                        }
                    )

            if entity_rows:
                ent_stmt = (
                    pg_insert(NewsItemEntity)
                    .values(entity_rows)
                    .on_conflict_do_nothing(
                        index_elements=["news_item_id", "entity_type", "entity_value"]
                    )
                )
                ent_res = session.execute(ent_stmt)
                if ent_res.rowcount and ent_res.rowcount > 0:
                    total_entities += ent_res.rowcount

        return BatchUpsertResult(
            inserted=total_inserted,
            updated=total_updated,
            skipped=skipped,
            entities_inserted=total_entities,
        )

    def upsert_checkpoint_success(
        self,
        session: Session,
        *,
        source_id: int,
        run_id: int,
        last_published_at_utc: datetime | None = None,
        last_external_id: str | None = None,
        last_canonical_url: str | None = None,
        last_manifest_url: str | None = None,
        last_manifest_md5: str | None = None,
        updated_at_utc: datetime | None = None,
    ) -> IngestionCheckpoint:
        """Advance source checkpoint after a successful ingestion run."""
        now = updated_at_utc or _utc_now()
        stmt = pg_insert(IngestionCheckpoint).values(
            source_id=source_id,
            last_successful_run_id=run_id,
            last_published_at_utc=last_published_at_utc,
            last_external_id=last_external_id,
            last_canonical_url=last_canonical_url,
            last_manifest_url=last_manifest_url,
            last_manifest_md5=last_manifest_md5,
            last_error_at_utc=None,
            last_error_message=None,
            updated_at_utc=now,
        )
        upsert_stmt = stmt.on_conflict_do_update(
            index_elements=[IngestionCheckpoint.source_id],
            set_={
                "last_successful_run_id": run_id,
                "last_published_at_utc": func.coalesce(
                    stmt.excluded.last_published_at_utc,
                    IngestionCheckpoint.last_published_at_utc,
                ),
                "last_external_id": func.coalesce(
                    stmt.excluded.last_external_id,
                    IngestionCheckpoint.last_external_id,
                ),
                "last_canonical_url": func.coalesce(
                    stmt.excluded.last_canonical_url,
                    IngestionCheckpoint.last_canonical_url,
                ),
                "last_manifest_url": func.coalesce(
                    stmt.excluded.last_manifest_url,
                    IngestionCheckpoint.last_manifest_url,
                ),
                "last_manifest_md5": func.coalesce(
                    stmt.excluded.last_manifest_md5,
                    IngestionCheckpoint.last_manifest_md5,
                ),
                "last_error_at_utc": None,
                "last_error_message": None,
                "updated_at_utc": now,
            },
        ).returning(IngestionCheckpoint.id)
        cp_id = session.execute(upsert_stmt).scalar_one()
        return session.get(IngestionCheckpoint, cp_id)  # type: ignore[return-value]

    def record_checkpoint_error(
        self,
        session: Session,
        *,
        source_id: int,
        error_message: str,
        error_at_utc: datetime | None = None,
    ) -> IngestionCheckpoint:
        """Record failure metadata on a checkpoint without advancing progress cursors."""
        now = error_at_utc or _utc_now()
        stmt = (
            pg_insert(IngestionCheckpoint)
            .values(
                source_id=source_id,
                last_error_at_utc=now,
                last_error_message=error_message,
                updated_at_utc=now,
            )
            .on_conflict_do_update(
                index_elements=[IngestionCheckpoint.source_id],
                set_={
                    "last_error_at_utc": now,
                    "last_error_message": error_message,
                    "updated_at_utc": now,
                },
            )
            .returning(IngestionCheckpoint.id)
        )
        cp_id = session.execute(stmt).scalar_one()
        return session.get(IngestionCheckpoint, cp_id)  # type: ignore[return-value]
