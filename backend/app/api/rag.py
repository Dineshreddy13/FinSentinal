from dataclasses import asdict
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.schemas_rag import (
    RagChunkDetailResponse,
    RagCorpusStatusResponse,
    RagDocumentDetailResponse,
    RagEntitySchema,
    RagIngestRequest,
    RagIngestResponse,
    RagRetrievedPassageResponse,
    RagRetrieveRequest,
    RagRetrieveResponse,
)
from app.core.config import get_settings
from app.db.repositories.rag import RagRepository
from app.db.session import get_db
from app.services.rag_embeddings import LocalEmbeddingService
from app.services.rag_ingestion import RagIngestionService
from app.services.rag_retrieval import RagRetrievalQuery, RagRetrievalService

router = APIRouter(prefix="/rag", tags=["rag"])


@lru_cache
def get_embedding_service() -> LocalEmbeddingService:
    """Return a cached lazy-loading embedding service (never loaded at startup)."""
    return LocalEmbeddingService(get_settings())


@router.get("/status", response_model=RagCorpusStatusResponse)
def get_rag_status(
    db: Annotated[Session, Depends(get_db)],
    embedding_service: Annotated[LocalEmbeddingService, Depends(get_embedding_service)],
) -> RagCorpusStatusResponse:
    """Return indexed corpus counts and pinned embedding configuration."""
    settings = get_settings()
    corpus = RagRepository(db).get_corpus_status()
    return RagCorpusStatusResponse(
        total_documents=corpus.total_documents,
        indexed_documents=corpus.indexed_documents,
        skipped_documents=corpus.skipped_documents,
        failed_documents=corpus.failed_documents,
        total_chunks=corpus.total_chunks,
        documents_by_source_kind=corpus.documents_by_source_kind,
        latest_indexed_at_utc=corpus.latest_indexed_at_utc,
        pipeline_version=settings.rag_pipeline_version,
        embedding_model_id=settings.rag_embedding_model_id,
        embedding_model_revision=settings.rag_embedding_model_revision,
        embedding_model_license=settings.rag_embedding_model_license,
        embedding_dimension=settings.rag_embedding_dimension,
        pipeline_versions_present=corpus.pipeline_versions_present,
        embedding_revisions_present=corpus.embedding_revisions_present,
        model_loaded=embedding_service.is_loaded,
    )


@router.post("/ingest", response_model=RagIngestResponse)
def ingest_rag_corpus(
    payload: RagIngestRequest,
    db: Annotated[Session, Depends(get_db)],
    embedding_service: Annotated[LocalEmbeddingService, Depends(get_embedding_service)],
) -> RagIngestResponse:
    """Trigger idempotent RAG chunking and embedding over persisted news and events."""
    service = RagIngestionService(
        db,
        settings=get_settings(),
        embedding_service=embedding_service,
    )
    summary = service.ingest_corpus(
        include_news=payload.include_news,
        include_events=payload.include_events,
        authorized_documents=payload.authorized_documents,
        limit=payload.limit,
        reprocess=payload.reprocess,
    )
    db.commit()
    return RagIngestResponse(**asdict(summary))


@router.post("/retrieve", response_model=RagRetrieveResponse)
def retrieve_evidence(
    payload: RagRetrieveRequest,
    db: Annotated[Session, Depends(get_db)],
    embedding_service: Annotated[LocalEmbeddingService, Depends(get_embedding_service)],
) -> RagRetrieveResponse:
    """Run hybrid pgvector semantic + PostgreSQL FTS retrieval over indexed evidence."""
    service = RagRetrievalService(
        db,
        settings=get_settings(),
        embedding_service=embedding_service,
    )
    result = service.retrieve(
        RagRetrievalQuery(
            query=payload.query,
            top_k=payload.top_k,
            candidate_limit=payload.candidate_limit,
            company=payload.company,
            event_category=payload.event_category,
            source_key=payload.source_key,
            source_kind=payload.source_kind,
            date_from=payload.date_from,
            date_to=payload.date_to,
            semantic_weight=payload.semantic_weight,
            lexical_weight=payload.lexical_weight,
            rrf_k=payload.rrf_k,
        )
    )
    passages = [
        RagRetrievedPassageResponse(
            chunk_id=item.chunk_id,
            document_id=item.document_id,
            document_key=item.document_key,
            source_kind=item.source_kind,
            source_key=item.source_key,
            source_name=item.source_name,
            title=item.title,
            canonical_url=item.canonical_url,
            published_at_utc=item.published_at_utc,
            event_category=item.event_category,
            chunk_index=item.chunk_index,
            char_start=item.char_start,
            char_end=item.char_end,
            passage_text=item.passage_text,
            chunk_hash=item.chunk_hash,
            entities=[RagEntitySchema(**ent.model_dump()) for ent in item.entities],
            semantic_score=item.semantic_score,
            lexical_score=item.lexical_score,
            combined_score=item.combined_score,
            semantic_rank=item.semantic_rank,
            lexical_rank=item.lexical_rank,
            retrieval_channels=item.retrieval_channels,
            embedding_model_id=item.embedding_model_id,
            embedding_model_revision=item.embedding_model_revision,
            pipeline_version=item.pipeline_version,
        )
        for item in result.results
    ]
    return RagRetrieveResponse(
        query=result.query,
        ranking_strategy=result.ranking_strategy,
        rrf_k=result.rrf_k,
        semantic_weight=result.semantic_weight,
        lexical_weight=result.lexical_weight,
        semantic_candidate_count=result.semantic_candidate_count,
        lexical_candidate_count=result.lexical_candidate_count,
        result_count=len(passages),
        results=passages,
        boundary_note=result.boundary_note,
    )


@router.get("/documents/{document_id}", response_model=RagDocumentDetailResponse)
def get_rag_document_detail(
    document_id: int,
    db: Annotated[Session, Depends(get_db)],
) -> RagDocumentDetailResponse:
    """Return full normalized document text, linked entities, and chunks for evidence inspection."""
    doc = RagRepository(db).get_document_detail(document_id)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="RAG document not found")
    return RagDocumentDetailResponse(
        document_id=doc.id,
        document_key=doc.document_key,
        source_kind=doc.source_kind,
        news_item_id=doc.news_item_id,
        financial_event_id=doc.financial_event_id,
        source_key=doc.source_key,
        source_name=doc.source_name,
        title=doc.title,
        canonical_url=doc.canonical_url,
        published_at_utc=doc.published_at_utc,
        event_category=doc.event_category,
        normalized_text=doc.normalized_text,
        content_hash=doc.content_hash,
        pipeline_version=doc.pipeline_version,
        embedding_model_id=doc.embedding_model_id,
        embedding_model_revision=doc.embedding_model_revision,
        status=doc.status,
        skip_reason=doc.skip_reason,
        error_message=doc.error_message,
        indexed_at_utc=doc.indexed_at_utc,
        created_at_utc=doc.created_at_utc,
        updated_at_utc=doc.updated_at_utc,
        entities=[
            RagEntitySchema(
                entity_id=ent.entity_id,
                canonical_key=ent.canonical_key,
                display_name=ent.display_name,
                ticker=ent.ticker,
                resolution_status=ent.resolution_status,
            )
            for ent in sorted(doc.entities, key=lambda e: e.canonical_key)
        ],
        chunks=[
            RagChunkDetailResponse(
                chunk_id=chunk.id,
                chunk_index=chunk.chunk_index,
                chunk_text=chunk.chunk_text,
                chunk_hash=chunk.chunk_hash,
                token_count_approx=chunk.token_count_approx,
                char_start=chunk.char_start,
                char_end=chunk.char_end,
                embedding_model_id=chunk.embedding_model_id,
                embedding_model_revision=chunk.embedding_model_revision,
                pipeline_version=chunk.pipeline_version,
                created_at_utc=chunk.created_at_utc,
            )
            for chunk in sorted(doc.chunks, key=lambda c: c.chunk_index)
        ],
    )
