import hashlib
import math
from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.api.rag import get_embedding_service
from app.core.config import Settings
from app.db.repositories.rag import (
    RagCorpusStatus,
    RagRepository,
    RankedChunkHit,
    build_disjunctive_tsquery_text,
)
from app.db.session import get_db
from app.main import app
from app.services.rag_embeddings import (
    BGE_QUERY_INSTRUCTION,
    LocalEmbeddingService,
)
from app.services.rag_ingestion import (
    RagIngestionService,
    prepare_authorized_document,
)
from app.services.rag_processing import (
    AuthorizedResearchDocumentInput,
    RagEntityMetadata,
    chunk_text_with_overlap,
    normalize_rag_text,
)
from app.services.rag_retrieval import (
    RAG_BOUNDARY_NOTE,
    RagRetrievalQuery,
    RagRetrievalService,
    combine_hits_rrf,
)


def _make_unit_vector(dim: int, seed_index: int = 0) -> list[float]:
    vec = [0.0] * dim
    vec[seed_index % dim] = 1.0
    return vec


class _FakeEmbeddingBackend:
    def __init__(self, *, dim: int = 384, vectors_override: list[list[float]] | None = None):
        self._dim = dim
        self._vectors_override = vectors_override
        self.calls: list[list[str]] = []

    @property
    def dimension(self) -> int:
        return self._dim

    @property
    def device(self) -> str:
        return "cpu"

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self._vectors_override is not None:
            return self._vectors_override
        out: list[list[float]] = []
        for idx, text in enumerate(texts):
            if "FAIL_EMBEDDING" in text:
                raise RuntimeError("Simulated local inference OOM")
            # Deterministic normalized vector seeded by digest byte
            digest = hashlib.sha256(text.encode("utf-8")).digest()
            vec = [((b / 255.0) - 0.5) for b in digest] + [0.0] * (self._dim - len(digest))
            vec[idx % self._dim] += 1.0
            norm = math.sqrt(sum(v * v for v in vec))
            out.append([v / norm for v in vec])
        return out


class _FakeSession:
    def __init__(self) -> None:
        self.committed = False

    def begin_nested(self):
        return nullcontext()

    def commit(self) -> None:
        self.committed = True


class _FakeRagRepository:
    def __init__(self) -> None:
        self.news_items = []
        self.events = []
        self.entity_map = {}
        self.docs_by_key: dict[str, SimpleNamespace] = {}
        self.docs_by_id: dict[int, SimpleNamespace] = {}
        self._next_doc_id = 1
        self._next_chunk_id = 1
        self.semantic_hits: list[RankedChunkHit] = []
        self.lexical_hits: list[RankedChunkHit] = []
        self.last_filter_kwargs: dict[str, object] = {}

    def list_news_items_for_rag(self, *, limit=None):
        return self.news_items[:limit] if limit else list(self.news_items)

    def list_financial_events_for_rag(self, *, limit=None):
        return self.events[:limit] if limit else list(self.events)

    def get_resolved_entities_by_news_item_ids(self, news_item_ids):
        return {nid: self.entity_map.get(nid, []) for nid in news_item_ids}

    def get_document_by_key(self, document_key: str):
        return self.docs_by_key.get(document_key)

    def get_document_detail(self, document_id: int):
        return self.docs_by_id.get(document_id)

    def find_indexed_by_content_hash(
        self,
        content_hash: str,
        *,
        pipeline_version: str,
        embedding_model_id: str,
        embedding_model_revision: str,
        exclude_document_key: str | None = None,
    ):
        for doc in self.docs_by_key.values():
            if (
                doc.content_hash == content_hash
                and doc.status == "indexed"
                and doc.pipeline_version == pipeline_version
                and doc.embedding_model_id == embedding_model_id
                and doc.embedding_model_revision == embedding_model_revision
                and doc.document_key != exclude_document_key
            ):
                return doc
        return None

    def upsert_non_indexed_document(
        self,
        prepared,
        *,
        pipeline_version: str,
        embedding_model_id: str,
        embedding_model_revision: str,
        status: str,
        skip_reason: str | None = None,
        error_message: str | None = None,
    ):
        now = datetime.now(UTC)
        existing = self.docs_by_key.get(prepared.document_key)
        doc_id = existing.id if existing else self._next_doc_id
        if existing is None:
            self._next_doc_id += 1
        doc = SimpleNamespace(
            id=doc_id,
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
            indexed_at_utc=None,
            created_at_utc=existing.created_at_utc if existing else now,
            updated_at_utc=now,
            entities=list(prepared.entities),
            chunks=[],
        )
        self.docs_by_key[prepared.document_key] = doc
        self.docs_by_id[doc_id] = doc
        return doc

    def upsert_indexed_document_with_chunks(
        self,
        prepared,
        chunks,
        embeddings,
        *,
        pipeline_version: str,
        embedding_model_id: str,
        embedding_model_revision: str,
    ):
        now = datetime.now(UTC)
        existing = self.docs_by_key.get(prepared.document_key)
        doc_id = existing.id if existing else self._next_doc_id
        if existing is None:
            self._next_doc_id += 1

        chunk_rows = []
        for spec, _vec in zip(chunks, embeddings, strict=True):
            cid = self._next_chunk_id
            self._next_chunk_id += 1
            chunk_rows.append(
                SimpleNamespace(
                    id=cid,
                    document_id=doc_id,
                    chunk_index=spec.chunk_index,
                    chunk_text=spec.chunk_text,
                    chunk_hash=spec.chunk_hash,
                    token_count_approx=spec.token_count_approx,
                    char_start=spec.char_start,
                    char_end=spec.char_end,
                    embedding_model_id=embedding_model_id,
                    embedding_model_revision=embedding_model_revision,
                    pipeline_version=pipeline_version,
                    created_at_utc=now,
                )
            )

        doc = SimpleNamespace(
            id=doc_id,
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
            status="indexed",
            skip_reason=None,
            error_message=None,
            indexed_at_utc=now,
            created_at_utc=existing.created_at_utc if existing else now,
            updated_at_utc=now,
            entities=list(prepared.entities),
            chunks=chunk_rows,
        )
        self.docs_by_key[prepared.document_key] = doc
        self.docs_by_id[doc_id] = doc
        return doc

    def search_semantic_chunks(self, query_vector, **kwargs):
        self.last_filter_kwargs = {"mode": "semantic", "query_len": len(query_vector), **kwargs}
        return list(self.semantic_hits)[: kwargs.get("limit", 25)]

    def search_lexical_chunks(self, query, **kwargs):
        self.last_filter_kwargs = {"mode": "lexical", "query": query, **kwargs}
        return list(self.lexical_hits)[: kwargs.get("limit", 25)]

    def get_corpus_status(self) -> RagCorpusStatus:
        indexed = sum(1 for d in self.docs_by_key.values() if d.status == "indexed")
        skipped = sum(1 for d in self.docs_by_key.values() if d.status == "skipped")
        failed = sum(1 for d in self.docs_by_key.values() if d.status == "failed")
        total_chunks = sum(len(d.chunks) for d in self.docs_by_key.values())
        by_kind: dict[str, int] = {}
        for d in self.docs_by_key.values():
            by_kind[d.source_kind] = by_kind.get(d.source_kind, 0) + 1
        return RagCorpusStatus(
            total_documents=len(self.docs_by_key),
            indexed_documents=indexed,
            skipped_documents=skipped,
            failed_documents=failed,
            total_chunks=total_chunks,
            documents_by_source_kind=by_kind,
            latest_indexed_at_utc=datetime.now(UTC) if indexed else None,
            pipeline_versions_present=sorted(
                {d.pipeline_version for d in self.docs_by_key.values()}
            ),
            embedding_revisions_present=sorted(
                {d.embedding_model_revision for d in self.docs_by_key.values()}
            ),
        )


def test_normalize_and_chunking_with_deterministic_overlap() -> None:
    raw = "RBI   issued guidelines.\r\n\r\n\r\n  Banks must verify KYC records.   "
    norm = normalize_rag_text(raw)
    assert norm == "RBI issued guidelines.\n\nBanks must verify KYC records."

    sentences = [
        f"Sentence {i} discusses NIFTY 50 regulatory capital norms and quarterly disclosures."
        for i in range(10)
    ]
    long_text = " ".join(sentences)
    chunks = chunk_text_with_overlap(long_text, max_chars=240, overlap_chars=60)
    assert len(chunks) >= 4
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    for i, c in enumerate(chunks):
        assert len(c.chunk_text) <= 240
        assert c.char_start < c.char_end
        assert c.chunk_text == long_text[c.char_start : c.char_end]
        if i > 0:
            # Overlapping character span ensures context continuity across boundary.
            assert c.char_start < chunks[i - 1].char_end

    # Deterministic re-chunking produces identical hashes.
    chunks_repeat = chunk_text_with_overlap(long_text, max_chars=240, overlap_chars=60)
    assert [c.chunk_hash for c in chunks] == [c.chunk_hash for c in chunks_repeat]

    with pytest.raises(ValueError):
        chunk_text_with_overlap("hello", max_chars=100, overlap_chars=100)


def test_embedding_service_lazy_loading_and_validation() -> None:
    settings = Settings(rag_embedding_dimension=384)
    backend = _FakeEmbeddingBackend(dim=384)
    service = LocalEmbeddingService(settings=settings, backend_factory=lambda _s: backend)

    assert service.is_loaded is False
    passage_vecs = service.embed_passages(["HDFC Bank quarterly earnings rose 12 percent."])
    assert service.is_loaded is True
    assert len(passage_vecs) == 1
    assert len(passage_vecs[0]) == 384
    assert math.isclose(math.sqrt(sum(v * v for v in passage_vecs[0])), 1.0, rel_tol=1e-5)
    assert backend.calls[0] == ["HDFC Bank quarterly earnings rose 12 percent."]

    query_vec = service.embed_query("HDFC earnings")
    assert len(query_vec) == 384
    assert backend.calls[1][0] == f"{BGE_QUERY_INSTRUCTION}HDFC earnings"

    # Dimension mismatch rejected explicitly
    bad_dim_service = LocalEmbeddingService(
        settings=settings,
        backend_factory=lambda _s: _FakeEmbeddingBackend(dim=128),
    )
    with pytest.raises(ValueError, match="dimension"):
        bad_dim_service.embed_passages(["test"])

    # Zero-norm vector rejected explicitly
    zero_service = LocalEmbeddingService(
        settings=settings,
        backend_factory=lambda _s: _FakeEmbeddingBackend(dim=384, vectors_override=[[0.0] * 384]),
    )
    with pytest.raises(ValueError, match="zero L2 norm"):
        zero_service.embed_passages(["test"])


def test_ingestion_idempotency_dedup_reprocessing_and_failure_isolation() -> None:
    settings = Settings(
        rag_embedding_dimension=384,
        rag_pipeline_version="1.0.0",
        rag_chunk_size_chars=500,
        rag_chunk_overlap_chars=80,
    )
    backend = _FakeEmbeddingBackend(dim=384)
    embedding_service = LocalEmbeddingService(settings=settings, backend_factory=lambda _s: backend)
    repo = _FakeRagRepository()
    session = _FakeSession()

    ts = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
    repo.news_items = [
        SimpleNamespace(
            id=1,
            title="RBI issues master directions for digital lending",
            summary="Regulated entities must ensure transparent loan disclosures.",
            language="en",
            canonical_url="https://www.rbi.org.in/press/1",
            source_attribution="RBI Press Releases",
            published_at_utc=ts,
            source=SimpleNamespace(
                source_key="rbi_press_releases", source_name="RBI Press Releases"
            ),
            entities=[SimpleNamespace(entity_type="ORG", entity_value="Reserve Bank of India")],
        ),
        SimpleNamespace(
            id=2,
            title="Infosys Limited",
            summary="See attached file",
            language="en",
            canonical_url="https://nsearchives.nseindia.com/2.pdf",
            source_attribution="NSE Corporate Announcements",
            published_at_utc=ts,
            source=SimpleNamespace(
                source_key="nse_announcements", source_name="NSE Corporate Announcements"
            ),
            entities=[],
        ),
    ]
    repo.entity_map = {
        1: [
            (
                SimpleNamespace(
                    id=10,
                    canonical_key="REG:RBI",
                    canonical_name="Reserve Bank of India",
                    ticker=None,
                ),
                "resolved",
            )
        ]
    }
    repo.events = [
        SimpleNamespace(
            id=101,
            event_category="regulatory_policy",
            headline="RBI clarifies digital lending guidelines",
            event_date_utc=ts,
            first_seen_at_utc=ts,
            factual_certainty="reported_source_fact",
            resolution_status="resolved",
            event_entities=[
                SimpleNamespace(
                    id=1,
                    entity_id=10,
                    entity=SimpleNamespace(
                        id=10,
                        canonical_key="REG:RBI",
                        canonical_name="Reserve Bank of India",
                        ticker=None,
                    ),
                    mention_text="RBI",
                    normalized_mention="rbi",
                    resolution_status="resolved",
                    relationship_role="regulator",
                )
            ],
            evidences=[
                SimpleNamespace(
                    id=1,
                    news_item=repo.news_items[0],
                    evidence_title="RBI issues master directions for digital lending",
                    evidence_snippet="Transparent loan disclosures required.",
                    source_attribution="RBI Press Releases",
                )
            ],
        )
    ]

    auth_docs = [
        AuthorizedResearchDocumentInput(
            external_id="auth-1",
            source_key="nse_circular_auth",
            source_name="Authorized NSE Circular",
            title="HDFC Bank Dividend Update",
            content="HDFC Bank declared an interim dividend for FY26 shareholders.",
            canonical_url="https://example.org/hdfc-dividend",
            published_at_utc=ts,
            event_category="corporate_action",
            entities=[
                RagEntityMetadata(
                    entity_id=20,
                    canonical_key="NSE:HDFCBANK",
                    display_name="HDFC Bank Limited",
                    ticker="HDFCBANK",
                    resolution_status="resolved",
                )
            ],
        ),
        # Identical normalized text -> must be skipped as duplicate_content_hash
        AuthorizedResearchDocumentInput(
            external_id="auth-2-dup",
            source_key="nse_circular_auth",
            source_name="Authorized NSE Circular",
            title="HDFC Bank Dividend Update",
            content="HDFC Bank declared an interim dividend for FY26 shareholders.",
            canonical_url="https://example.org/hdfc-dividend-dup",
            published_at_utc=ts,
        ),
        # Simulated inference error on one document must not fail the batch
        AuthorizedResearchDocumentInput(
            external_id="auth-3-fail",
            source_key="nse_circular_auth",
            source_name="Authorized NSE Circular",
            title="Failing Document",
            content="FAIL_EMBEDDING triggers simulated inference failure.",
            published_at_utc=ts,
        ),
    ]

    service = RagIngestionService(
        session,
        settings=settings,
        embedding_service=embedding_service,
        repository=repo,  # type: ignore[arg-type]
    )
    first_run = service.ingest_corpus(authorized_documents=auth_docs)
    assert first_run.indexed_documents == 3  # news_item:1, financial_event:101, auth-1
    assert first_run.non_informative_skipped == 1  # news_item:2
    assert first_run.duplicate_skipped == 1  # auth-2-dup
    assert first_run.failed_documents == 1  # auth-3-fail
    assert repo.docs_by_key["news_item:2"].skip_reason == "non_informative_news_text"
    assert repo.docs_by_key["authorized_doc:auth-2-dup"].skip_reason == "duplicate_content_hash"
    assert repo.docs_by_key["authorized_doc:auth-3-fail"].status == "failed"
    assert "RuntimeError" in repo.docs_by_key["authorized_doc:auth-3-fail"].error_message
    calls_after_first = len(backend.calls)

    # Second run is fully idempotent: already-indexed docs are skipped with zero new embeddings
    second_run = service.ingest_corpus(authorized_documents=[auth_docs[0], auth_docs[1]])
    assert second_run.indexed_documents == 0
    assert second_run.unchanged_skipped == 3
    assert second_run.duplicate_skipped == 1
    assert len(backend.calls) == calls_after_first

    # Version bump triggers reprocessing cleanly
    v2_settings = settings.model_copy(update={"rag_pipeline_version": "2.0.0"})
    v2_service = RagIngestionService(
        session,
        settings=v2_settings,
        embedding_service=embedding_service,
        repository=repo,  # type: ignore[arg-type]
    )
    reprocess_run = v2_service.ingest_corpus(authorized_documents=[auth_docs[0]])
    assert reprocess_run.reprocessed_documents == 3
    assert repo.docs_by_key["authorized_doc:auth-1"].pipeline_version == "2.0.0"
    assert repo.docs_by_key["authorized_doc:auth-1"].chunks[0].pipeline_version == "2.0.0"


def test_hybrid_rrf_ranking_and_attribution() -> None:
    ts = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    doc_a = SimpleNamespace(
        id=1,
        document_key="financial_event:1",
        source_kind="financial_event",
        source_key="finsentinel_events",
        source_name="FinSentinel Event Intelligence",
        title="RBI Penalty Action",
        canonical_url="https://www.rbi.org.in/press/penalty",
        published_at_utc=ts,
        event_category="regulatory_policy",
        entities=[
            SimpleNamespace(
                entity_id=10,
                canonical_key="REG:RBI",
                display_name="Reserve Bank of India",
                ticker=None,
                resolution_status="resolved",
            )
        ],
    )
    doc_b = SimpleNamespace(
        id=2,
        document_key="news_item:5",
        source_kind="news_item",
        source_key="nse_announcements",
        source_name="NSE Corporate Announcements",
        title="TCS Quarterly Earnings",
        canonical_url="https://nsearchives.nseindia.com/tcs.pdf",
        published_at_utc=ts,
        event_category=None,
        entities=[],
    )
    chunk_a = SimpleNamespace(
        id=101,
        chunk_index=0,
        char_start=0,
        char_end=72,
        chunk_text="RBI imposed regulatory directions on non-compliant digital lenders.",
        chunk_hash="hash-a",
        embedding_model_id="BAAI/bge-small-en-v1.5",
        embedding_model_revision="5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
        pipeline_version="1.0.0",
    )
    chunk_b = SimpleNamespace(
        id=102,
        chunk_index=0,
        char_start=0,
        char_end=60,
        chunk_text="TCS announced Q3 dividend and steady revenue growth.",
        chunk_hash="hash-b",
        embedding_model_id="BAAI/bge-small-en-v1.5",
        embedding_model_revision="5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
        pipeline_version="1.0.0",
    )

    # Chunk A appears #2 semantically and #1 lexically -> beats chunk B (#1 sem only) under RRF.
    semantic_hits = [
        RankedChunkHit(chunk=chunk_b, document=doc_b, rank=1, score=0.81),  # type: ignore[arg-type]
        RankedChunkHit(chunk=chunk_a, document=doc_a, rank=2, score=0.79),  # type: ignore[arg-type]
    ]
    lexical_hits = [
        RankedChunkHit(chunk=chunk_a, document=doc_a, rank=1, score=0.45),  # type: ignore[arg-type]
    ]

    ranked = combine_hits_rrf(semantic_hits, lexical_hits, top_k=5, rrf_k=60)
    assert len(ranked) == 2
    assert ranked[0].chunk_id == 101
    assert ranked[0].retrieval_channels == ["semantic_pgvector", "lexical_fts"]
    expected_rrf_a = round(1.0 / 62 + 1.0 / 61, 8)
    assert ranked[0].combined_score == expected_rrf_a
    assert ranked[0].canonical_url == "https://www.rbi.org.in/press/penalty"
    assert ranked[1].retrieval_channels == ["semantic_pgvector"]

    # Empty retrieval returns empty list cleanly
    assert combine_hits_rrf([], [], top_k=5) == []


def test_retrieval_service_filters_and_empty_behavior() -> None:
    settings = Settings(rag_embedding_dimension=384)
    backend = _FakeEmbeddingBackend(dim=384)
    embedding_service = LocalEmbeddingService(settings=settings, backend_factory=lambda _s: backend)
    repo = _FakeRagRepository()
    service = RagRetrievalService(
        _FakeSession(),
        settings=settings,
        embedding_service=embedding_service,
        repository=repo,  # type: ignore[arg-type,arg-type]
    )

    result = service.retrieve(
        RagRetrievalQuery(
            query="RBI digital lending compliance",
            company="RBI",
            event_category="regulatory_policy",
            source_key="rbi_press_releases",
            top_k=4,
        )
    )
    assert result.results == []
    assert result.boundary_note == RAG_BOUNDARY_NOTE
    assert repo.last_filter_kwargs["company"] == "RBI"
    assert repo.last_filter_kwargs["event_category"] == "regulatory_policy"
    assert repo.last_filter_kwargs["source_key"] == "rbi_press_releases"

    with pytest.raises(ValueError, match="date_from"):
        service.retrieve(
            RagRetrievalQuery(
                query="earnings",
                date_from=datetime(2026, 12, 10, tzinfo=UTC),
                date_to=datetime(2026, 12, 1, tzinfo=UTC),
            )
        )


def test_disjunctive_tsquery_and_pgvector_sql_compilation() -> None:
    ts_str = build_disjunctive_tsquery_text("What did RBI announce about HDFC Bank dividends?")
    assert ts_str == "rbi | announce | hdfc | bank | dividends"
    assert build_disjunctive_tsquery_text("... ! ? ") is None

    captured_sql: list[str] = []

    class _CapturingSession:
        def execute(self, stmt):
            compiled = str(
                stmt.compile(
                    dialect=postgresql.dialect(),
                    compile_kwargs={"literal_binds": False},
                )
            )
            captured_sql.append(compiled)
            return SimpleNamespace(all=lambda: [])

    repo = RagRepository(_CapturingSession())  # type: ignore[arg-type]
    repo.search_semantic_chunks(
        _make_unit_vector(384),
        company="TCS",
        event_category="earnings_results",
        source_key="nse_announcements",
        limit=10,
    )
    repo.search_lexical_chunks("TCS quarterly earnings", company="TCS", limit=10)

    assert len(captured_sql) == 2
    assert "<=>" in captured_sql[0]  # pgvector cosine distance operator
    assert "search_tsv @@ to_tsquery" in captured_sql[1]
    assert "ts_rank_cd" in captured_sql[1]


def test_rag_api_routes_status_ingest_retrieve_and_detail() -> None:
    repo = _FakeRagRepository()
    session = _FakeSession()
    settings = Settings(rag_embedding_dimension=384)
    backend = _FakeEmbeddingBackend(dim=384)
    embedding_service = LocalEmbeddingService(settings=settings, backend_factory=lambda _s: backend)

    ts = datetime(2026, 12, 2, 11, 0, tzinfo=UTC)
    prep = prepare_authorized_document(
        AuthorizedResearchDocumentInput(
            external_id="doc-api-1",
            source_key="authorized_filing",
            source_name="Authorized Test Filing",
            title="Infosys FY26 Guidance Revision",
            content="Infosys revised FY26 constant currency revenue guidance upward.",
            canonical_url="https://example.org/infy-guidance",
            published_at_utc=ts,
            event_category="earnings_results",
            entities=[
                RagEntityMetadata(
                    entity_id=12,
                    canonical_key="NSE:INFY",
                    display_name="Infosys Limited",
                    ticker="INFY",
                    resolution_status="resolved",
                )
            ],
        )
    )
    chunks = chunk_text_with_overlap(prep.normalized_text)
    doc = repo.upsert_indexed_document_with_chunks(
        prep,
        chunks,
        [_make_unit_vector(384)],
        pipeline_version="1.0.0",
        embedding_model_id=settings.rag_embedding_model_id,
        embedding_model_revision=settings.rag_embedding_model_revision,
    )
    repo.semantic_hits = [
        RankedChunkHit(chunk=doc.chunks[0], document=doc, rank=1, score=0.91)  # type: ignore[arg-type]
    ]
    repo.lexical_hits = [
        RankedChunkHit(chunk=doc.chunks[0], document=doc, rank=1, score=0.62)  # type: ignore[arg-type]
    ]

    # Patch RagRepository inside app.api.rag / rag_retrieval via dependency overrides + monkeypatch
    from app.api import rag as rag_api_module
    from app.services import rag_retrieval as rag_retrieval_module

    orig_api_repo = rag_api_module.RagRepository
    orig_ret_repo = rag_retrieval_module.RagRepository
    rag_api_module.RagRepository = lambda _db: repo  # type: ignore[assignment]
    rag_retrieval_module.RagRepository = lambda _db: repo  # type: ignore[assignment]
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_embedding_service] = lambda: embedding_service

    try:
        client = TestClient(app)

        status_resp = client.get("/api/v1/rag/status")
        assert status_resp.status_code == 200
        status_data = status_resp.json()
        assert status_data["indexed_documents"] == 1
        assert status_data["embedding_model_id"] == "BAAI/bge-small-en-v1.5"
        assert status_data["embedding_dimension"] == 384
        # Status check must NEVER trigger model loading!
        assert embedding_service.is_loaded is False

        retrieve_resp = client.post(
            "/api/v1/rag/retrieve",
            json={"query": "Infosys revenue guidance", "company": "INFY", "top_k": 5},
        )
        assert retrieve_resp.status_code == 200
        rdata = retrieve_resp.json()
        assert rdata["result_count"] == 1
        assert rdata["boundary_note"] == RAG_BOUNDARY_NOTE
        hit = rdata["results"][0]
        assert hit["document_key"] == "authorized_doc:doc-api-1"
        assert hit["semantic_score"] == 0.91
        assert hit["lexical_score"] == 0.62
        assert hit["canonical_url"] == "https://example.org/infy-guidance"

        detail_resp = client.get(f"/api/v1/rag/documents/{doc.id}")
        assert detail_resp.status_code == 200
        assert detail_resp.json()["title"] == "Infosys FY26 Guidance Revision"
        assert len(detail_resp.json()["chunks"]) == 1

        not_found_resp = client.get("/api/v1/rag/documents/99999")
        assert not_found_resp.status_code == 404

        invalid_resp = client.post("/api/v1/rag/retrieve", json={"query": "   "})
        assert invalid_resp.status_code == 422
    finally:
        rag_api_module.RagRepository = orig_api_repo
        rag_retrieval_module.RagRepository = orig_ret_repo
        app.dependency_overrides.clear()
