import math
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.api.schemas import (
    DashboardSummaryResponse,
    EvaluationBoundaryInfo,
    EventEntityDetail,
    EventEvidenceItem,
    FinancialEventDetailResponse,
    FinancialEventListItem,
    IngestionStatusSummary,
    NewsArticleDetailResponse,
    NewsArticleListItem,
    NewsEntityTag,
    PaginatedEventsResponse,
    PaginatedNewsResponse,
    PaginatedSentimentResponse,
    RelatedEventBrief,
    SegmentTypeSummary,
    SentimentDistribution,
    SentimentPredictionItem,
    SentimentStateSummary,
    SentimentSummaryResponse,
    SourceOption,
    ensure_utc,
)
from app.core.config import Settings, get_settings
from app.db.models import FinancialEvent, SentimentProcessingState
from app.db.repositories.read_views import (
    NewsRowRecord,
    ResearchReadRepository,
    SentimentRowRecord,
)

_EVALUATION_NOTE = (
    "FinBERT predictions represent model probability outputs only, not measured evaluation "
    "accuracy. Ground-truth evaluation metrics are omitted until human annotations are recorded."
)


def _split_csv(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _total_pages(total: int, page_size: int) -> int:
    if total <= 0:
        return 0
    return math.ceil(total / page_size)


def _map_news_item(
    row: NewsRowRecord,
    *,
    entities: list[NewsEntityTag],
    sentiment_state: SentimentProcessingState | None,
) -> NewsArticleListItem:
    item = row.item
    src = row.source
    state_dto = (
        SentimentStateSummary(
            status=sentiment_state.status,
            inference_version=sentiment_state.inference_version,
            model_id=sentiment_state.model_id,
            model_revision=sentiment_state.model_revision,
            segments_scored=sentiment_state.segments_scored,
            segments_skipped=sentiment_state.segments_skipped,
            processed_at_utc=ensure_utc(sentiment_state.processed_at_utc),
        )
        if sentiment_state is not None
        else None
    )
    return NewsArticleListItem(
        id=item.id,
        source_key=src.source_key,
        source_name=src.source_name,
        title=item.title,
        summary=item.summary,
        url=item.url,
        canonical_url=item.canonical_url,
        source_attribution=item.source_attribution,
        domain=item.domain,
        language=item.language,
        published_at_utc=ensure_utc(item.published_at_utc) if item.published_at_utc else None,
        first_seen_at_utc=ensure_utc(item.first_seen_at_utc),
        last_fetched_at_utc=ensure_utc(item.last_fetched_at_utc),
        entities=entities,
        sentiment_state=state_dto,
    )


def _map_sentiment_row(rec: SentimentRowRecord) -> SentimentPredictionItem:
    seg = rec.sentiment
    pub = rec.published_at_utc
    return SentimentPredictionItem(
        id=seg.id,
        news_item_id=seg.news_item_id,
        news_title=rec.news_title,
        source_key=rec.source_key,
        source_name=rec.source_name,
        published_at_utc=ensure_utc(pub) if isinstance(pub, datetime) else None,
        segment_type=seg.segment_type,
        segment_index=seg.segment_index,
        input_hash=seg.input_hash,
        status=seg.status,
        skip_reason=seg.skip_reason,
        predicted_label=seg.predicted_label if seg.status == "scored" else None,
        model_confidence=seg.model_confidence if seg.status == "scored" else None,
        positive_prob=seg.positive_prob if seg.status == "scored" else None,
        negative_prob=seg.negative_prob if seg.status == "scored" else None,
        neutral_prob=seg.neutral_prob if seg.status == "scored" else None,
        model_id=seg.model_id,
        model_revision=seg.model_revision,
        inference_version=seg.inference_version,
        device=seg.device,
        processed_at_utc=ensure_utc(seg.processed_at_utc),
    )


class ResearchQueryService:
    """Service orchestrating read-only queries and deterministic DTO mapping."""

    def __init__(
        self,
        repository: ResearchReadRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repo = repository or ResearchReadRepository()
        self._settings = settings or get_settings()

    def _hydrate_events(
        self, session: Session, events: list[FinancialEvent]
    ) -> list[FinancialEventListItem]:
        event_ids = [ev.id for ev in events]
        entities_by_event = self._repo.load_entities_for_events(session, event_ids)
        evidences_by_event = self._repo.load_evidences_for_events(session, event_ids)

        mapped: list[FinancialEventListItem] = []
        for ev in events:
            ent_dtos = [
                EventEntityDetail(
                    id=ee.id,
                    entity_id=ee.entity_id,
                    canonical_key=ent.canonical_key if ent else None,
                    canonical_name=ent.canonical_name if ent else None,
                    ticker=ent.ticker if ent else None,
                    sector=ent.sector if ent else None,
                    mention_text=ee.mention_text,
                    resolution_status=ee.resolution_status,
                    relationship_role=ee.relationship_role,
                    match_method=ee.match_method,
                    candidate_entity_keys=_split_csv(ee.candidate_entity_keys),
                )
                for ee, ent in entities_by_event.get(ev.id, [])
            ]
            ev_dtos = [
                EventEvidenceItem(
                    id=evi.id,
                    news_item_id=evi.news_item_id,
                    evidence_title=evi.evidence_title,
                    evidence_snippet=evi.evidence_snippet,
                    matched_terms=_split_csv(evi.matched_terms),
                    source_attribution=evi.source_attribution,
                    canonical_url=canonical_url,
                    published_at_utc=(
                        ensure_utc(evi.published_at_utc) if evi.published_at_utc else None
                    ),
                    extraction_confidence=evi.extraction_confidence,
                    factual_certainty=evi.factual_certainty,
                    extracted_at_utc=ensure_utc(evi.extracted_at_utc),
                )
                for evi, canonical_url in evidences_by_event.get(ev.id, [])
            ]
            mapped.append(
                FinancialEventListItem(
                    id=ev.id,
                    event_category=ev.event_category,
                    headline=ev.headline,
                    event_date_utc=ensure_utc(ev.event_date_utc) if ev.event_date_utc else None,
                    first_seen_at_utc=ensure_utc(ev.first_seen_at_utc),
                    last_updated_at_utc=ensure_utc(ev.last_updated_at_utc),
                    extraction_confidence=ev.extraction_confidence,
                    factual_certainty=ev.factual_certainty,
                    resolution_status=ev.resolution_status,
                    needs_review=ev.needs_review,
                    review_reason=ev.review_reason,
                    evidence_count=ev.evidence_count,
                    taxonomy_version=ev.taxonomy_version,
                    extraction_version=ev.extraction_version,
                    entities=ent_dtos,
                    evidences=ev_dtos,
                )
            )
        return mapped

    def _hydrate_news_rows(
        self, session: Session, rows: list[NewsRowRecord]
    ) -> list[NewsArticleListItem]:
        news_ids = [r.item.id for r in rows]
        ent_map = self._repo.load_entities_for_news_ids(session, news_ids)
        state_map = self._repo.load_sentiment_states_for_news_ids(session, news_ids)
        return [
            _map_news_item(
                row,
                entities=[
                    NewsEntityTag(entity_type=e.entity_type, entity_value=e.entity_value)
                    for e in ent_map.get(row.item.id, [])
                ],
                sentiment_state=state_map.get(row.item.id),
            )
            for row in rows
        ]

    def get_dashboard_summary(
        self,
        session: Session,
        *,
        inference_version: str | None = None,
    ) -> DashboardSummaryResponse:
        target_version = inference_version or self._settings.finbert_inference_version
        news_count, events_count, review_count = self._repo.count_news_and_events(session)

        sentiment_summary = self.get_sentiment_summary(
            session,
            inference_version=target_version,
        )
        recent_news_rows, _ = self._repo.list_news_paginated(session, page=1, page_size=5)
        recent_events_rows, _ = self._repo.list_events_paginated(session, page=1, page_size=5)
        latest_run = self._repo.get_latest_ingestion_run(session)
        sources = self._repo.list_sources(session)

        latest_ingestion_dto = None
        if latest_run is not None:
            run, src = latest_run
            latest_ingestion_dto = IngestionStatusSummary(
                id=run.id,
                provider_key=run.provider_key,
                source_key=src.source_key if src else None,
                source_name=src.source_name if src else None,
                status=run.status,
                started_at_utc=ensure_utc(run.started_at_utc),
                finished_at_utc=ensure_utc(run.finished_at_utc) if run.finished_at_utc else None,
                source_timestamp_utc=(
                    ensure_utc(run.source_timestamp_utc) if run.source_timestamp_utc else None
                ),
                ingestion_delay_seconds=run.ingestion_delay_seconds,
                items_fetched=run.items_fetched,
                items_inserted=run.items_inserted,
                items_updated=run.items_updated,
                items_skipped=run.items_skipped,
                error_type=run.error_type,
            )

        return DashboardSummaryResponse(
            generated_at_utc=datetime.now(UTC),
            news_count=news_count,
            events_count=events_count,
            events_needing_review_count=review_count,
            sentiment_total_segments=sentiment_summary.total_segments,
            sentiment_scored_count=sentiment_summary.scored_segments,
            sentiment_skipped_count=sentiment_summary.skipped_segments,
            active_inference_version=sentiment_summary.inference_version,
            active_model_id=sentiment_summary.model_id,
            active_model_revision=sentiment_summary.model_revision,
            sentiment_distribution=sentiment_summary.label_distribution,
            skip_reasons=sentiment_summary.skip_reasons,
            evaluation_boundary=sentiment_summary.evaluation_boundary,
            latest_ingestion=latest_ingestion_dto,
            recent_news=self._hydrate_news_rows(session, recent_news_rows),
            recent_events=self._hydrate_events(session, recent_events_rows),
            sources=[
                SourceOption(
                    source_key=s.source_key,
                    source_name=s.source_name,
                    source_type=s.source_type,
                )
                for s in sources
            ],
        )

    def list_news(
        self,
        session: Session,
        *,
        page: int,
        page_size: int,
        source_key: str | None = None,
        query: str | None = None,
    ) -> PaginatedNewsResponse:
        rows, total = self._repo.list_news_paginated(
            session,
            page=page,
            page_size=page_size,
            source_key=source_key,
            query=query,
        )
        sources = self._repo.list_sources(session)
        return PaginatedNewsResponse(
            items=self._hydrate_news_rows(session, rows),
            total=total,
            page=page,
            page_size=page_size,
            total_pages=_total_pages(total, page_size),
            available_sources=[
                SourceOption(
                    source_key=s.source_key,
                    source_name=s.source_name,
                    source_type=s.source_type,
                )
                for s in sources
            ],
        )

    def get_news_detail(self, session: Session, news_id: int) -> NewsArticleDetailResponse | None:
        row = self._repo.get_news_detail(session, news_id)
        if row is None:
            return None
        base_item = self._hydrate_news_rows(session, [row])[0]
        related_events = self._repo.load_related_events_for_news(session, news_id)
        sentiments = self._repo.load_sentiments_for_news(session, news_id)

        sentiment_dtos = [
            _map_sentiment_row(
                SentimentRowRecord(
                    sentiment=seg,
                    news_title=row.item.title,
                    published_at_utc=row.item.published_at_utc,
                    source_key=row.source.source_key,
                    source_name=row.source.source_name,
                )
            )
            for seg in sentiments
        ]
        return NewsArticleDetailResponse(
            **base_item.model_dump(),
            ingestion_delay_seconds=row.item.ingestion_delay_seconds,
            related_events=[
                RelatedEventBrief(
                    id=ev.id,
                    event_category=ev.event_category,
                    headline=ev.headline,
                    event_date_utc=ensure_utc(ev.event_date_utc) if ev.event_date_utc else None,
                    extraction_confidence=ev.extraction_confidence,
                    resolution_status=ev.resolution_status,
                    needs_review=ev.needs_review,
                )
                for ev in related_events
            ],
            sentiments=sentiment_dtos,
        )

    def list_events(
        self,
        session: Session,
        *,
        page: int,
        page_size: int,
        category: str | None = None,
        needs_review: bool | None = None,
        resolution_status: str | None = None,
    ) -> PaginatedEventsResponse:
        events, total = self._repo.list_events_paginated(
            session,
            page=page,
            page_size=page_size,
            category=category,
            needs_review=needs_review,
            resolution_status=resolution_status,
        )
        categories, statuses = self._repo.list_event_filter_options(session)
        return PaginatedEventsResponse(
            items=self._hydrate_events(session, events),
            total=total,
            page=page,
            page_size=page_size,
            total_pages=_total_pages(total, page_size),
            available_categories=categories,
            available_resolution_statuses=statuses,
        )

    def get_event_detail(
        self, session: Session, event_id: int
    ) -> FinancialEventDetailResponse | None:
        ev = self._repo.get_event_by_id(session, event_id)
        if ev is None:
            return None
        hydrated = self._hydrate_events(session, [ev])[0]
        return FinancialEventDetailResponse(
            **hydrated.model_dump(),
            event_fingerprint=ev.event_fingerprint,
        )

    def get_sentiment_summary(
        self,
        session: Session,
        *,
        inference_version: str | None = None,
    ) -> SentimentSummaryResponse:
        available_versions, available_statuses = self._repo.list_sentiment_filter_options(session)
        resolved_version = inference_version or (
            self._settings.finbert_inference_version
            if self._settings.finbert_inference_version in available_versions
            else (
                available_versions[0]
                if available_versions
                else self._settings.finbert_inference_version
            )
        )

        seg_rows, skip_reasons, state_counts, meta = self._repo.get_sentiment_aggregates(
            session,
            inference_version=resolved_version,
        )
        by_type = [
            SegmentTypeSummary(
                segment_type=seg_type,
                total_segments=total,
                scored_segments=scored,
                skipped_segments=skipped,
                positive=pos,
                negative=neg,
                neutral=neu,
                avg_confidence=avg_conf,
            )
            for seg_type, total, scored, skipped, pos, neg, neu, avg_conf in seg_rows
        ]
        total_segments = sum(item.total_segments for item in by_type)
        scored_segments = sum(item.scored_segments for item in by_type)
        skipped_segments = sum(item.skipped_segments for item in by_type)
        dist = SentimentDistribution(
            positive=sum(item.positive for item in by_type),
            negative=sum(item.negative for item in by_type),
            neutral=sum(item.neutral for item in by_type),
        )
        model_id = meta[0] if meta else self._settings.finbert_model_id
        model_rev = meta[1] if meta else self._settings.finbert_model_revision
        eff_ver = meta[2] if meta else resolved_version

        return SentimentSummaryResponse(
            model_id=model_id,
            model_revision=model_rev,
            inference_version=eff_ver if resolved_version != "all" else "all",
            available_inference_versions=available_versions,
            available_statuses=available_statuses,
            total_segments=total_segments,
            scored_segments=scored_segments,
            skipped_segments=skipped_segments,
            label_distribution=dist,
            by_segment_type=by_type,
            skip_reasons=skip_reasons,
            processing_state_counts=state_counts,
            evaluation_boundary=EvaluationBoundaryInfo(
                measured_accuracy=None,
                annotated_samples=0,
                note=_EVALUATION_NOTE,
            ),
        )

    def list_sentiments(
        self,
        session: Session,
        *,
        page: int,
        page_size: int,
        predicted_label: str | None = None,
        segment_type: str | None = None,
        status: str | None = None,
        inference_version: str | None = None,
    ) -> PaginatedSentimentResponse:
        available_versions, available_statuses = self._repo.list_sentiment_filter_options(session)
        resolved_version = inference_version or (
            self._settings.finbert_inference_version
            if self._settings.finbert_inference_version in available_versions
            else (
                available_versions[0]
                if available_versions
                else self._settings.finbert_inference_version
            )
        )
        rows, total = self._repo.list_sentiments_paginated(
            session,
            page=page,
            page_size=page_size,
            predicted_label=predicted_label,
            segment_type=segment_type,
            status=status,
            inference_version=resolved_version,
        )
        return PaginatedSentimentResponse(
            items=[_map_sentiment_row(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=_total_pages(total, page_size),
            available_inference_versions=available_versions,
            available_statuses=available_statuses,
        )
