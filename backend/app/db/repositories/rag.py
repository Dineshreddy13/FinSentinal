import re
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session, selectinload

from app.db.models import (
    Entity,
    EventEntity,
    EventEvidence,
    FinancialEvent,
    NewsItem,
    RagDocument,
    RagDocumentChunk,
    RagDocumentEntity,
)
from app.services.rag_processing import PreparedRagDocument, RagChunkSpec

_TOKEN_RE = re.compile(r"[A-Za-z0-9]{2,}")
_QUERY_STOPWORDS = frozenset(
    {
        "what",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "whose",
        "why",
        "how",
        "are",
        "was",
        "were",
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "these",
        "those",
        "have",
        "has",
        "had",
        "did",
        "does",
        "into",
        "about",
        "between",
        "their",
        "there",
        "they",
        "them",
        "will",
        "would",
        "could",
        "should",
        "been",
        "being",
        "over",
        "under",
        "any",
        "all",
    }
)


def build_disjunctive_tsquery_text(query: str) -> str | None:
    """Convert natural-language text into a safe PostgreSQL OR tsquery string."""
    raw_tokens = _TOKEN_RE.findall(query.lower())
    if not raw_tokens:
        return None
    meaningful = [tok for tok in raw_tokens if tok not in _QUERY_STOPWORDS]
    tokens = meaningful or raw_tokens
    # Deduplicate preserving order so long queries stay concise and bounded.
    deduped = list(dict.fromkeys(tokens))[:16]
    return " | ".join(deduped)


@dataclass(frozen=True, slots=True)
class RankedChunkHit:
    """Raw single-channel retrieval hit (semantic or lexical) from PostgreSQL."""

    chunk: RagDocumentChunk
    document: RagDocument
    rank: int
    score: float


@dataclass(frozen=True, slots=True)
class RagCorpusStatus:
    """Aggregate status of the local RAG pgvector corpus."""

    total_documents: int
    indexed_documents: int
    skipped_documents: int
    failed_documents: int
    total_chunks: int
    documents_by_source_kind: dict[str, int]
    latest_indexed_at_utc: datetime | None
    pipeline_versions_present: list[str]
    embedding_revisions_present: list[str]


class RagRepository:
    """Repository for RAG documents, entities, pgvector chunks, and hybrid SQL queries."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def list_news_items_for_rag(self, *, limit: int | None = None) -> list[NewsItem]:
        """Load persisted news items ordered deterministically by ID."""
        stmt = (
            select(NewsItem)
            .options(selectinload(NewsItem.source), selectinload(NewsItem.entities))
            .order_by(asc(NewsItem.id))
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        return list(self._session.scalars(stmt).all())

    def get_resolved_entities_by_news_item_ids(
        self, news_item_ids: list[int]
    ) -> dict[int, list[tuple[Entity, str]]]:
        """Load already-resolved company/regulator entities linked via event evidence."""
        if not news_item_ids:
            return {}
        stmt = (
            select(EventEvidence.news_item_id, Entity, EventEntity.resolution_status)
            .join(EventEntity, EventEvidence.event_id == EventEntity.event_id)
            .join(Entity, EventEntity.entity_id == Entity.id)
            .where(EventEvidence.news_item_id.in_(news_item_ids))
            .order_by(asc(EventEvidence.news_item_id), asc(Entity.id))
        )
        mapping: dict[int, list[tuple[Entity, str]]] = {}
        seen: set[tuple[int, int]] = set()
        for news_item_id, entity, res_status in self._session.execute(stmt).all():
            key = (int(news_item_id), int(entity.id))
            if key in seen:
                continue
            seen.add(key)
            mapping.setdefault(int(news_item_id), []).append((entity, str(res_status)))
        return mapping

    def list_financial_events_for_rag(self, *, limit: int | None = None) -> list[FinancialEvent]:
        """Load persisted financial events with entities and supporting evidence."""
        stmt = (
            select(FinancialEvent)
            .options(
                selectinload(FinancialEvent.event_entities).selectinload(
                    # type: ignore[arg-type]
                    FinancialEvent.event_entities.property.mapper.class_.entity
                ),
                selectinload(FinancialEvent.evidences).selectinload(
                    FinancialEvent.evidences.property.mapper.class_.news_item
                ),
            )
            .order_by(asc(FinancialEvent.id))
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        return list(self._session.scalars(stmt).all())

    def get_document_by_key(self, document_key: str) -> RagDocument | None:
        """Fetch an indexed/tracked RAG document by unique document_key."""
        stmt = (
            select(RagDocument)
            .options(selectinload(RagDocument.entities), selectinload(RagDocument.chunks))
            .where(RagDocument.document_key == document_key)
        )
        return self._session.scalars(stmt).first()

    def get_document_detail(self, document_id: int) -> RagDocument | None:
        """Fetch one RAG document with entities and ordered chunks by primary key."""
        stmt = (
            select(RagDocument)
            .options(selectinload(RagDocument.entities), selectinload(RagDocument.chunks))
            .where(RagDocument.id == document_id)
        )
        return self._session.scalars(stmt).first()

    def find_indexed_by_content_hash(
        self,
        content_hash: str,
        *,
        pipeline_version: str,
        embedding_model_id: str,
        embedding_model_revision: str,
        exclude_document_key: str | None = None,
    ) -> RagDocument | None:
        """Check whether identical content is already indexed under current versions."""
        stmt = select(RagDocument).where(
            RagDocument.content_hash == content_hash,
            RagDocument.status == "indexed",
            RagDocument.pipeline_version == pipeline_version,
            RagDocument.embedding_model_id == embedding_model_id,
            RagDocument.embedding_model_revision == embedding_model_revision,
        )
        if exclude_document_key is not None:
            stmt = stmt.where(RagDocument.document_key != exclude_document_key)
        return self._session.scalars(stmt.order_by(asc(RagDocument.id))).first()

    def _upsert_document_header(
        self,
        prepared: PreparedRagDocument,
        *,
        pipeline_version: str,
        embedding_model_id: str,
        embedding_model_revision: str,
        status: str,
        skip_reason: str | None = None,
        error_message: str | None = None,
        indexed_at_utc: datetime | None = None,
    ) -> RagDocument:
        existing = self.get_document_by_key(prepared.document_key)
        if existing is None:
            doc = RagDocument(
                document_key=prepared.document_key,
                source_kind=prepared.source_kind,
                news_item_id=prepared.news_item_id,
                financial_event_id=prepared.financial_event_id,
                source_key=prepared.source_key,
                source_name=prepared.source_name,
                title=prepared.title,
                canonical_url=prepared.canonical_url,
                published_at_utc=prepared.published_at_utc,
                event_category=prepared.event_category,
                normalized_text=prepared.normalized_text,
                content_hash=prepared.content_hash,
                pipeline_version=pipeline_version,
                embedding_model_id=embedding_model_id,
                embedding_model_revision=embedding_model_revision,
                status=status,
                skip_reason=skip_reason,
                error_message=error_message,
                indexed_at_utc=indexed_at_utc,
            )
            self._session.add(doc)
            self._session.flush()
        else:
            doc = existing
            doc.source_kind = prepared.source_kind
            doc.news_item_id = prepared.news_item_id
            doc.financial_event_id = prepared.financial_event_id
            doc.source_key = prepared.source_key
            doc.source_name = prepared.source_name
            doc.title = prepared.title
            doc.canonical_url = prepared.canonical_url
            doc.published_at_utc = prepared.published_at_utc
            doc.event_category = prepared.event_category
            doc.normalized_text = prepared.normalized_text
            doc.content_hash = prepared.content_hash
            doc.pipeline_version = pipeline_version
            doc.embedding_model_id = embedding_model_id
            doc.embedding_model_revision = embedding_model_revision
            doc.status = status
            doc.skip_reason = skip_reason
            doc.error_message = error_message
            if indexed_at_utc is not None or status != "indexed":
                doc.indexed_at_utc = indexed_at_utc

        doc.entities.clear()
        self._session.flush()
        for ent in prepared.entities:
            doc.entities.append(
                RagDocumentEntity(
                    entity_id=ent.entity_id,
                    canonical_key=ent.canonical_key,
                    display_name=ent.display_name,
                    ticker=ent.ticker,
                    resolution_status=ent.resolution_status,
                )
            )
        return doc

    def upsert_non_indexed_document(
        self,
        prepared: PreparedRagDocument,
        *,
        pipeline_version: str,
        embedding_model_id: str,
        embedding_model_revision: str,
        status: str,
        skip_reason: str | None = None,
        error_message: str | None = None,
    ) -> RagDocument:
        """Record a skipped or failed document and remove any obsolete chunks."""
        doc = self._upsert_document_header(
            prepared,
            pipeline_version=pipeline_version,
            embedding_model_id=embedding_model_id,
            embedding_model_revision=embedding_model_revision,
            status=status,
            skip_reason=skip_reason,
            error_message=error_message,
            indexed_at_utc=None,
        )
        doc.chunks.clear()
        self._session.flush()
        return doc

    def upsert_indexed_document_with_chunks(
        self,
        prepared: PreparedRagDocument,
        chunks: list[RagChunkSpec],
        embeddings: list[list[float]],
        *,
        pipeline_version: str,
        embedding_model_id: str,
        embedding_model_revision: str,
    ) -> RagDocument:
        """Atomically persist one indexed RAG document, entities, and vector/FTS chunks."""
        if len(chunks) != len(embeddings):
            raise ValueError("Chunk list and embedding vector list must have equal length.")

        doc = self._upsert_document_header(
            prepared,
            pipeline_version=pipeline_version,
            embedding_model_id=embedding_model_id,
            embedding_model_revision=embedding_model_revision,
            status="indexed",
            skip_reason=None,
            error_message=None,
            indexed_at_utc=datetime.now(UTC),
        )
        doc.chunks.clear()
        self._session.flush()

        for spec, vector in zip(chunks, embeddings, strict=True):
            doc.chunks.append(
                RagDocumentChunk(
                    chunk_index=spec.chunk_index,
                    chunk_text=spec.chunk_text,
                    chunk_hash=spec.chunk_hash,
                    token_count_approx=spec.token_count_approx,
                    char_start=spec.char_start,
                    char_end=spec.char_end,
                    embedding=vector,
                    embedding_model_id=embedding_model_id,
                    embedding_model_revision=embedding_model_revision,
                    pipeline_version=pipeline_version,
                )
            )
        self._session.flush()
        return doc

    def get_corpus_status(self) -> RagCorpusStatus:
        """Return aggregate corpus counts and indexing versions from PostgreSQL."""
        status_rows = self._session.execute(
            select(RagDocument.status, func.count(RagDocument.id)).group_by(RagDocument.status)
        ).all()
        counts_by_status = {str(status): int(cnt) for status, cnt in status_rows}

        kind_rows = self._session.execute(
            select(RagDocument.source_kind, func.count(RagDocument.id)).group_by(
                RagDocument.source_kind
            )
        ).all()
        by_kind = {str(kind): int(cnt) for kind, cnt in kind_rows}

        total_chunks = int(self._session.scalar(select(func.count(RagDocumentChunk.id))) or 0)
        latest_indexed = self._session.scalar(select(func.max(RagDocument.indexed_at_utc)))
        pipeline_versions = sorted(
            str(v)
            for v in self._session.scalars(select(RagDocument.pipeline_version).distinct()).all()
            if v
        )
        revisions = sorted(
            str(v)
            for v in self._session.scalars(
                select(RagDocument.embedding_model_revision).distinct()
            ).all()
            if v
        )
        return RagCorpusStatus(
            total_documents=sum(counts_by_status.values()),
            indexed_documents=counts_by_status.get("indexed", 0),
            skipped_documents=counts_by_status.get("skipped", 0),
            failed_documents=counts_by_status.get("failed", 0),
            total_chunks=total_chunks,
            documents_by_source_kind=by_kind,
            latest_indexed_at_utc=latest_indexed,
            pipeline_versions_present=pipeline_versions,
            embedding_revisions_present=revisions,
        )

    def _apply_document_filters(
        self,
        stmt,
        *,
        company: str | None = None,
        event_category: str | None = None,
        source_key: str | None = None,
        source_kind: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ):
        stmt = stmt.where(RagDocument.status == "indexed")
        if company:
            pattern = f"%{company.strip()}%"
            stmt = stmt.where(
                RagDocument.entities.any(
                    (func.upper(RagDocumentEntity.ticker) == company.strip().upper())
                    | (RagDocumentEntity.canonical_key.ilike(company.strip()))
                    | (RagDocumentEntity.display_name.ilike(pattern))
                )
            )
        if event_category:
            stmt = stmt.where(RagDocument.event_category == event_category.strip())
        if source_key:
            stmt = stmt.where(RagDocument.source_key == source_key.strip())
        if source_kind:
            stmt = stmt.where(RagDocument.source_kind == source_kind.strip())
        if date_from is not None:
            stmt = stmt.where(RagDocument.published_at_utc >= date_from)
        if date_to is not None:
            stmt = stmt.where(RagDocument.published_at_utc <= date_to)
        return stmt

    def search_semantic_chunks(
        self,
        query_vector: list[float],
        *,
        limit: int = 25,
        company: str | None = None,
        event_category: str | None = None,
        source_key: str | None = None,
        source_kind: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[RankedChunkHit]:
        """Search indexed chunks by pgvector cosine similarity with metadata filters."""
        distance_expr = RagDocumentChunk.embedding.cosine_distance(query_vector)
        stmt = (
            select(RagDocumentChunk, distance_expr.label("cosine_distance"))
            .join(RagDocument, RagDocumentChunk.document_id == RagDocument.id)
            .options(
                selectinload(RagDocumentChunk.document).selectinload(RagDocument.entities),
            )
        )
        stmt = self._apply_document_filters(
            stmt,
            company=company,
            event_category=event_category,
            source_key=source_key,
            source_kind=source_kind,
            date_from=date_from,
            date_to=date_to,
        )
        stmt = stmt.order_by(asc(distance_expr), asc(RagDocumentChunk.id)).limit(limit)
        rows = self._session.execute(stmt).all()
        hits: list[RankedChunkHit] = []
        for idx, (chunk, dist) in enumerate(rows, start=1):
            similarity = max(-1.0, min(1.0, 1.0 - float(dist)))
            hits.append(
                RankedChunkHit(
                    chunk=chunk,
                    document=chunk.document,
                    rank=idx,
                    score=similarity,
                )
            )
        return hits

    def search_lexical_chunks(
        self,
        query: str,
        *,
        limit: int = 25,
        company: str | None = None,
        event_category: str | None = None,
        source_key: str | None = None,
        source_kind: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[RankedChunkHit]:
        """Search indexed chunks using PostgreSQL full-text search with GIN index."""
        ts_text = build_disjunctive_tsquery_text(query)
        if not ts_text:
            return []

        ts_query = func.to_tsquery("english", ts_text)
        rank_expr = func.ts_rank_cd(RagDocumentChunk.search_tsv, ts_query, 32)
        stmt = (
            select(RagDocumentChunk, rank_expr.label("fts_rank"))
            .join(RagDocument, RagDocumentChunk.document_id == RagDocument.id)
            .options(
                selectinload(RagDocumentChunk.document).selectinload(RagDocument.entities),
            )
            .where(RagDocumentChunk.search_tsv.op("@@")(ts_query))
        )
        stmt = self._apply_document_filters(
            stmt,
            company=company,
            event_category=event_category,
            source_key=source_key,
            source_kind=source_kind,
            date_from=date_from,
            date_to=date_to,
        )
        stmt = stmt.order_by(desc(rank_expr), asc(RagDocumentChunk.id)).limit(limit)
        rows = self._session.execute(stmt).all()
        hits: list[RankedChunkHit] = []
        for idx, (chunk, score) in enumerate(rows, start=1):
            hits.append(
                RankedChunkHit(
                    chunk=chunk,
                    document=chunk.document,
                    rank=idx,
                    score=float(score),
                )
            )
        return hits
