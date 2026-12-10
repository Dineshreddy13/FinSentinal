from dataclasses import dataclass
from time import perf_counter

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.models import Entity, FinancialEvent, NewsItem
from app.db.repositories.rag import RagRepository
from app.services.rag_embeddings import LocalEmbeddingService
from app.services.rag_processing import (
    AuthorizedResearchDocumentInput,
    PreparedRagDocument,
    RagEntityMetadata,
    chunk_text_with_overlap,
    compute_rag_hash,
    ensure_utc_datetime,
    normalize_rag_text,
)
from app.services.sentiment import (
    assess_segment_informativeness,
    is_supported_english_text,
)


@dataclass(frozen=True, slots=True)
class RagIngestionSummary:
    """Audit summary of one RAG corpus indexing run."""

    total_candidates: int
    indexed_documents: int
    reprocessed_documents: int
    unchanged_skipped: int
    duplicate_skipped: int
    non_informative_skipped: int
    failed_documents: int
    chunks_written: int
    duration_seconds: float
    pipeline_version: str
    embedding_model_id: str
    embedding_model_revision: str


def prepare_news_item_document(
    item: NewsItem,
    *,
    resolved_entities: list[tuple[Entity, str]] | None = None,
) -> PreparedRagDocument:
    """Build a normalized RAG document from a persisted NewsItem without scraping."""
    clean_title = normalize_rag_text(item.title)
    clean_summary = normalize_rag_text(item.summary)

    headline_ok, _headline_skip = assess_segment_informativeness(
        clean_title, segment_type="headline"
    )
    summary_ok, _summary_skip = assess_segment_informativeness(
        clean_summary, segment_type="summary"
    )

    sections: list[str] = []
    if clean_title and headline_ok:
        sections.append(clean_title)
    if clean_summary and summary_ok:
        sections.append(clean_summary)

    combined_text = normalize_rag_text("\n\n".join(sections))
    skip_reason: str | None = None
    if not combined_text or (not headline_ok and not summary_ok):
        skip_reason = "non_informative_news_text"
    else:
        supported, lang_reason = is_supported_english_text(
            combined_text, declared_language=item.language
        )
        if not supported:
            skip_reason = lang_reason or "unsupported_language"

    entities_by_key: dict[str, RagEntityMetadata] = {}
    for entity, res_status in resolved_entities or []:
        entities_by_key[entity.canonical_key] = RagEntityMetadata(
            entity_id=entity.id,
            canonical_key=entity.canonical_key,
            display_name=entity.canonical_name,
            ticker=entity.ticker,
            resolution_status=res_status,
        )
    for nie in item.entities:
        if nie.entity_type.upper() in {"ORG", "ORGANIZATION"}:
            norm_val = normalize_rag_text(nie.entity_value)
            if not norm_val:
                continue
            key = f"gkg_org:{norm_val.lower().replace(' ', '_')[:96]}"
            if not any(
                e.display_name.lower() == norm_val.lower() for e in entities_by_key.values()
            ):
                entities_by_key.setdefault(
                    key,
                    RagEntityMetadata(
                        entity_id=None,
                        canonical_key=key,
                        display_name=norm_val,
                        ticker=None,
                        resolution_status="unlinked_gkg",
                    ),
                )

    source_key = item.source.source_key if item.source else "unknown"
    source_name = item.source.source_name if item.source else item.source_attribution
    normalized_for_hash = combined_text or clean_title or f"news_item:{item.id}"

    return PreparedRagDocument(
        document_key=f"news_item:{item.id}",
        source_kind="news_item",
        news_item_id=item.id,
        source_key=source_key,
        source_name=source_name,
        title=clean_title or f"News Item {item.id}",
        canonical_url=item.canonical_url,
        published_at_utc=ensure_utc_datetime(item.published_at_utc),
        normalized_text=normalized_for_hash,
        content_hash=compute_rag_hash(normalized_for_hash),
        entities=list(entities_by_key.values()),
        skip_reason=skip_reason,
    )


def prepare_financial_event_document(event: FinancialEvent) -> PreparedRagDocument:
    """Build a grounded RAG document from a persisted FinancialEvent and its evidence."""
    entities_by_key: dict[str, RagEntityMetadata] = {}
    entity_lines: list[str] = []

    for ee in sorted(event.event_entities, key=lambda row: row.id or 0):
        if ee.entity is not None:
            key = ee.entity.canonical_key
            display = ee.entity.canonical_name
            ticker = ee.entity.ticker
            entity_id = ee.entity.id
        else:
            key = f"mention:{ee.normalized_mention[:96]}"
            display = ee.mention_text
            ticker = None
            entity_id = None

        entities_by_key.setdefault(
            key,
            RagEntityMetadata(
                entity_id=entity_id,
                canonical_key=key,
                display_name=display,
                ticker=ticker,
                resolution_status=ee.resolution_status,
            ),
        )
        ticker_label = f" ({ticker})" if ticker else ""
        entity_lines.append(
            f"{display}{ticker_label} [{ee.relationship_role}, {ee.resolution_status}]"
        )

    evidence_lines: list[str] = []
    canonical_url: str | None = None
    for ev in sorted(event.evidences, key=lambda row: row.id or 0):
        if canonical_url is None and ev.news_item is not None:
            canonical_url = ev.news_item.canonical_url
        snippet = normalize_rag_text(ev.evidence_snippet)
        ev_title = normalize_rag_text(ev.evidence_title)
        if snippet and snippet.lower() != ev_title.lower():
            evidence_lines.append(f"- [{ev.source_attribution}] {ev_title}: {snippet}")
        else:
            evidence_lines.append(f"- [{ev.source_attribution}] {ev_title}")

    parts = [
        f"Event Category: {event.event_category}",
        f"Headline: {normalize_rag_text(event.headline)}",
        (
            f"Factual Certainty: {event.factual_certainty} | "
            f"Resolution Status: {event.resolution_status}"
        ),
    ]
    if entity_lines:
        parts.append(f"Linked Entities: {', '.join(entity_lines)}")
    if evidence_lines:
        parts.append("Supporting Evidence:\n" + "\n".join(evidence_lines))

    normalized_text = normalize_rag_text("\n\n".join(parts))
    published_at = ensure_utc_datetime(event.event_date_utc or event.first_seen_at_utc)

    return PreparedRagDocument(
        document_key=f"financial_event:{event.id}",
        source_kind="financial_event",
        financial_event_id=event.id,
        source_key="finsentinel_events",
        source_name="FinSentinel Event Intelligence",
        title=normalize_rag_text(event.headline),
        canonical_url=canonical_url,
        published_at_utc=published_at,
        event_category=event.event_category,
        normalized_text=normalized_text,
        content_hash=compute_rag_hash(normalized_text),
        entities=list(entities_by_key.values()),
    )


def prepare_authorized_document(doc: AuthorizedResearchDocumentInput) -> PreparedRagDocument:
    """Normalize an explicit caller-supplied authorized document without scraping."""
    clean_title = normalize_rag_text(doc.title)
    clean_content = normalize_rag_text(doc.content)
    if clean_content.lower().startswith(clean_title.lower()):
        normalized_text = clean_content
    else:
        normalized_text = normalize_rag_text(f"{clean_title}\n\n{clean_content}")

    skip_reason = "empty_document" if not normalized_text else None
    text_for_hash = normalized_text or clean_title or doc.external_id

    entities_by_key = {ent.canonical_key: ent for ent in doc.entities}
    return PreparedRagDocument(
        document_key=f"authorized_doc:{doc.external_id.strip()}",
        source_kind="authorized_document",
        source_key=doc.source_key.strip(),
        source_name=normalize_rag_text(doc.source_name),
        title=clean_title,
        canonical_url=doc.canonical_url,
        published_at_utc=ensure_utc_datetime(doc.published_at_utc),
        event_category=doc.event_category,
        normalized_text=text_for_hash,
        content_hash=compute_rag_hash(text_for_hash),
        entities=list(entities_by_key.values()),
        skip_reason=skip_reason,
    )


class RagIngestionService:
    """Coordinates idempotent chunking, local embedding, and pgvector persistence."""

    def __init__(
        self,
        session: Session,
        *,
        settings: Settings | None = None,
        embedding_service: LocalEmbeddingService | None = None,
        repository: RagRepository | None = None,
    ) -> None:
        self._session = session
        self._settings = settings or get_settings()
        self._embedding_service = embedding_service or LocalEmbeddingService(self._settings)
        self._repo = repository or RagRepository(session)

    def ingest_corpus(
        self,
        *,
        include_news: bool = True,
        include_events: bool = True,
        authorized_documents: list[AuthorizedResearchDocumentInput] | None = None,
        limit: int | None = None,
        reprocess: bool = False,
    ) -> RagIngestionSummary:
        """Index persisted news, financial events, and optional authorized docs."""
        started = perf_counter()
        candidates: list[PreparedRagDocument] = []

        if include_news:
            news_items = self._repo.list_news_items_for_rag(limit=limit)
            entity_map = self._repo.get_resolved_entities_by_news_item_ids(
                [item.id for item in news_items]
            )
            for item in news_items:
                candidates.append(
                    prepare_news_item_document(item, resolved_entities=entity_map.get(item.id))
                )

        if include_events:
            events = self._repo.list_financial_events_for_rag(limit=limit)
            for event in events:
                candidates.append(prepare_financial_event_document(event))

        for auth_doc in authorized_documents or []:
            candidates.append(prepare_authorized_document(auth_doc))

        pipeline_version = self._settings.rag_pipeline_version
        model_id = self._embedding_service.model_id
        model_rev = self._embedding_service.model_revision

        indexed_count = 0
        reprocessed_count = 0
        unchanged_skipped = 0
        duplicate_skipped = 0
        non_informative_skipped = 0
        failed_count = 0
        chunks_written = 0
        seen_hashes_in_run: set[str] = set()

        for candidate in candidates:
            if candidate.skip_reason is not None:
                with self._session.begin_nested():
                    self._repo.upsert_non_indexed_document(
                        candidate,
                        pipeline_version=pipeline_version,
                        embedding_model_id=model_id,
                        embedding_model_revision=model_rev,
                        status="skipped",
                        skip_reason=candidate.skip_reason,
                    )
                non_informative_skipped += 1
                continue

            existing = self._repo.get_document_by_key(candidate.document_key)
            if (
                not reprocess
                and existing is not None
                and existing.status == "indexed"
                and existing.content_hash == candidate.content_hash
                and existing.pipeline_version == pipeline_version
                and existing.embedding_model_id == model_id
                and existing.embedding_model_revision == model_rev
            ):
                unchanged_skipped += 1
                seen_hashes_in_run.add(candidate.content_hash)
                continue

            duplicate_doc = (
                candidate.content_hash in seen_hashes_in_run
                or self._repo.find_indexed_by_content_hash(
                    candidate.content_hash,
                    pipeline_version=pipeline_version,
                    embedding_model_id=model_id,
                    embedding_model_revision=model_rev,
                    exclude_document_key=candidate.document_key,
                )
                is not None
            )
            if duplicate_doc:
                with self._session.begin_nested():
                    self._repo.upsert_non_indexed_document(
                        candidate,
                        pipeline_version=pipeline_version,
                        embedding_model_id=model_id,
                        embedding_model_revision=model_rev,
                        status="skipped",
                        skip_reason="duplicate_content_hash",
                    )
                duplicate_skipped += 1
                continue

            try:
                chunks = chunk_text_with_overlap(
                    candidate.normalized_text,
                    max_chars=self._settings.rag_chunk_size_chars,
                    overlap_chars=self._settings.rag_chunk_overlap_chars,
                )
                if not chunks:
                    with self._session.begin_nested():
                        self._repo.upsert_non_indexed_document(
                            candidate,
                            pipeline_version=pipeline_version,
                            embedding_model_id=model_id,
                            embedding_model_revision=model_rev,
                            status="skipped",
                            skip_reason="empty_chunks",
                        )
                    non_informative_skipped += 1
                    continue

                vectors = self._embedding_service.embed_passages(
                    [chunk.chunk_text for chunk in chunks]
                )
                with self._session.begin_nested():
                    self._repo.upsert_indexed_document_with_chunks(
                        candidate,
                        chunks,
                        vectors,
                        pipeline_version=pipeline_version,
                        embedding_model_id=model_id,
                        embedding_model_revision=model_rev,
                    )
                seen_hashes_in_run.add(candidate.content_hash)
                chunks_written += len(chunks)
                if existing is not None:
                    reprocessed_count += 1
                else:
                    indexed_count += 1
            except Exception as exc:
                failed_count += 1
                with self._session.begin_nested():
                    self._repo.upsert_non_indexed_document(
                        candidate,
                        pipeline_version=pipeline_version,
                        embedding_model_id=model_id,
                        embedding_model_revision=model_rev,
                        status="failed",
                        error_message=f"{type(exc).__name__}: {exc}",
                    )

        duration = round(perf_counter() - started, 4)
        return RagIngestionSummary(
            total_candidates=len(candidates),
            indexed_documents=indexed_count,
            reprocessed_documents=reprocessed_count,
            unchanged_skipped=unchanged_skipped,
            duplicate_skipped=duplicate_skipped,
            non_informative_skipped=non_informative_skipped,
            failed_documents=failed_count,
            chunks_written=chunks_written,
            duration_seconds=duration,
            pipeline_version=pipeline_version,
            embedding_model_id=model_id,
            embedding_model_revision=model_rev,
        )
