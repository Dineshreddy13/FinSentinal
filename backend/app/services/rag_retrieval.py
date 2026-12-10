from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.repositories.rag import RagRepository, RankedChunkHit
from app.services.rag_embeddings import LocalEmbeddingService
from app.services.rag_processing import RagEntityMetadata

RAG_BOUNDARY_NOTE = (
    "Similarity, lexical, and Reciprocal Rank Fusion (RRF) scores indicate query-to-passage "
    "match strength only; they do not establish factual accuracy, causal impact, or investment "
    "recommendations."
)


@dataclass(frozen=True, slots=True)
class RagRetrievalQuery:
    """Typed filter and ranking parameters for hybrid RAG retrieval."""

    query: str
    top_k: int = 8
    candidate_limit: int = 30
    company: str | None = None
    event_category: str | None = None
    source_key: str | None = None
    source_kind: str | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    semantic_weight: float = 1.0
    lexical_weight: float = 1.0
    rrf_k: int = 60


@dataclass(frozen=True, slots=True)
class RagRetrievedPassage:
    """Source-grounded retrieved chunk with transparent multi-channel scoring."""

    chunk_id: int
    document_id: int
    document_key: str
    source_kind: str
    source_key: str
    source_name: str
    title: str
    canonical_url: str | None
    published_at_utc: datetime | None
    event_category: str | None
    chunk_index: int
    char_start: int
    char_end: int
    passage_text: str
    chunk_hash: str
    entities: list[RagEntityMetadata]
    semantic_score: float | None
    lexical_score: float | None
    combined_score: float
    semantic_rank: int | None
    lexical_rank: int | None
    retrieval_channels: list[str]
    embedding_model_id: str
    embedding_model_revision: str
    pipeline_version: str


@dataclass(frozen=True, slots=True)
class RagRetrievalResult:
    """Complete hybrid search response with strategy and epistemic boundary metadata."""

    query: str
    ranking_strategy: str
    rrf_k: int
    semantic_weight: float
    lexical_weight: float
    semantic_candidate_count: int
    lexical_candidate_count: int
    results: list[RagRetrievedPassage]
    boundary_note: str = RAG_BOUNDARY_NOTE


def combine_hits_rrf(
    semantic_hits: list[RankedChunkHit],
    lexical_hits: list[RankedChunkHit],
    *,
    top_k: int,
    rrf_k: int = 60,
    semantic_weight: float = 1.0,
    lexical_weight: float = 1.0,
) -> list[RagRetrievedPassage]:
    """Fuse dense vector and PostgreSQL FTS rankings via weighted Reciprocal Rank Fusion."""
    if rrf_k <= 0:
        raise ValueError("rrf_k must be positive.")
    if top_k <= 0:
        return []

    by_chunk: dict[int, dict[str, object]] = {}

    for hit in semantic_hits:
        entry = by_chunk.setdefault(
            hit.chunk.id,
            {
                "chunk": hit.chunk,
                "document": hit.document,
                "semantic_rank": None,
                "semantic_score": None,
                "lexical_rank": None,
                "lexical_score": None,
                "combined_score": 0.0,
            },
        )
        entry["semantic_rank"] = hit.rank
        entry["semantic_score"] = hit.score
        entry["combined_score"] = float(entry["combined_score"]) + (
            semantic_weight / (rrf_k + hit.rank)
        )

    for hit in lexical_hits:
        entry = by_chunk.setdefault(
            hit.chunk.id,
            {
                "chunk": hit.chunk,
                "document": hit.document,
                "semantic_rank": None,
                "semantic_score": None,
                "lexical_rank": None,
                "lexical_score": None,
                "combined_score": 0.0,
            },
        )
        entry["lexical_rank"] = hit.rank
        entry["lexical_score"] = hit.score
        entry["combined_score"] = float(entry["combined_score"]) + (
            lexical_weight / (rrf_k + hit.rank)
        )

    def _sort_key(item: dict[str, object]) -> tuple[float, int, float, int]:
        sem_rank = item["semantic_rank"]
        lex_rank = item["lexical_rank"]
        best_rank = min(
            int(sem_rank) if sem_rank is not None else 10**9,
            int(lex_rank) if lex_rank is not None else 10**9,
        )
        best_raw = max(
            float(item["semantic_score"]) if item["semantic_score"] is not None else -1.0,
            float(item["lexical_score"]) if item["lexical_score"] is not None else -1.0,
        )
        chunk = item["chunk"]
        chunk_id = int(getattr(chunk, "id", 0))
        return (-float(item["combined_score"]), best_rank, -best_raw, chunk_id)

    sorted_items = sorted(by_chunk.values(), key=_sort_key)[:top_k]

    passages: list[RagRetrievedPassage] = []
    for item in sorted_items:
        chunk = item["chunk"]
        doc = item["document"]
        channels: list[str] = []
        if item["semantic_rank"] is not None:
            channels.append("semantic_pgvector")
        if item["lexical_rank"] is not None:
            channels.append("lexical_fts")

        entities = [
            RagEntityMetadata(
                entity_id=ent.entity_id,
                canonical_key=ent.canonical_key,
                display_name=ent.display_name,
                ticker=ent.ticker,
                resolution_status=ent.resolution_status,
            )
            for ent in sorted(getattr(doc, "entities", []), key=lambda e: e.canonical_key)
        ]

        passages.append(
            RagRetrievedPassage(
                chunk_id=int(chunk.id),
                document_id=int(doc.id),
                document_key=str(doc.document_key),
                source_kind=str(doc.source_kind),
                source_key=str(doc.source_key),
                source_name=str(doc.source_name),
                title=str(doc.title),
                canonical_url=getattr(doc, "canonical_url", None),
                published_at_utc=getattr(doc, "published_at_utc", None),
                event_category=getattr(doc, "event_category", None),
                chunk_index=int(chunk.chunk_index),
                char_start=int(chunk.char_start),
                char_end=int(chunk.char_end),
                passage_text=str(chunk.chunk_text),
                chunk_hash=str(chunk.chunk_hash),
                entities=entities,
                semantic_score=(
                    round(float(item["semantic_score"]), 6)
                    if item["semantic_score"] is not None
                    else None
                ),
                lexical_score=(
                    round(float(item["lexical_score"]), 6)
                    if item["lexical_score"] is not None
                    else None
                ),
                combined_score=round(float(item["combined_score"]), 8),
                semantic_rank=(
                    int(item["semantic_rank"]) if item["semantic_rank"] is not None else None
                ),
                lexical_rank=(
                    int(item["lexical_rank"]) if item["lexical_rank"] is not None else None
                ),
                retrieval_channels=channels,
                embedding_model_id=str(chunk.embedding_model_id),
                embedding_model_revision=str(chunk.embedding_model_revision),
                pipeline_version=str(chunk.pipeline_version),
            )
        )

    return passages


class RagRetrievalService:
    """Hybrid dense pgvector + PostgreSQL FTS retrieval service (no LLM generation)."""

    def __init__(
        self,
        session: Session,
        *,
        settings: Settings | None = None,
        embedding_service: LocalEmbeddingService | None = None,
        repository: RagRepository | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._embedding_service = embedding_service or LocalEmbeddingService(self._settings)
        self._repo = repository or RagRepository(session)

    def retrieve(self, params: RagRetrievalQuery) -> RagRetrievalResult:
        """Execute filtered hybrid retrieval and return fused source-grounded passages."""
        cleaned_query = params.query.strip()
        if not cleaned_query:
            raise ValueError("Search query cannot be empty.")
        if (
            params.date_from is not None
            and params.date_to is not None
            and params.date_from > params.date_to
        ):
            raise ValueError("date_from cannot be later than date_to.")

        query_vector = self._embedding_service.embed_query(cleaned_query)
        semantic_hits = self._repo.search_semantic_chunks(
            query_vector,
            limit=params.candidate_limit,
            company=params.company,
            event_category=params.event_category,
            source_key=params.source_key,
            source_kind=params.source_kind,
            date_from=params.date_from,
            date_to=params.date_to,
        )
        lexical_hits = self._repo.search_lexical_chunks(
            cleaned_query,
            limit=params.candidate_limit,
            company=params.company,
            event_category=params.event_category,
            source_key=params.source_key,
            source_kind=params.source_kind,
            date_from=params.date_from,
            date_to=params.date_to,
        )

        passages = combine_hits_rrf(
            semantic_hits,
            lexical_hits,
            top_k=params.top_k,
            rrf_k=params.rrf_k,
            semantic_weight=params.semantic_weight,
            lexical_weight=params.lexical_weight,
        )
        return RagRetrievalResult(
            query=cleaned_query,
            ranking_strategy="reciprocal_rank_fusion",
            rrf_k=params.rrf_k,
            semantic_weight=params.semantic_weight,
            lexical_weight=params.lexical_weight,
            semantic_candidate_count=len(semantic_hits),
            lexical_candidate_count=len(lexical_hits),
            results=passages,
        )
