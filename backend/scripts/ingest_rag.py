"""Manual CLI command for local RAG embedding ingestion and hybrid retrieval verification.

Run explicitly from `backend/`:
    uv run python scripts/ingest_rag.py --limit 100
    uv run python scripts/ingest_rag.py --offline --query "RBI regulatory action"
"""

import argparse
import json
import resource
import sys
from dataclasses import asdict
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FinSentinel local RAG ingestion & retrieval CLI.")
    parser.add_argument("--limit", type=int, default=100, help="Max news/events per source kind.")
    parser.add_argument("--device", choices=("cpu", "cuda"), default=None)
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Require local cached weights only (local_files_only=True).",
    )
    parser.add_argument("--reprocess", action="store_true", help="Force chunk/vector regeneration.")
    parser.add_argument("--skip-ingest", action="store_true", help="Skip indexing and run query.")
    parser.add_argument("--query", type=str, default=None, help="Optional hybrid retrieval query.")
    parser.add_argument("--company", type=str, default=None, help="Optional entity/ticker filter.")
    parser.add_argument(
        "--category", type=str, default=None, help="Optional event_category filter."
    )
    parser.add_argument("--source-key", type=str, default=None, help="Optional source_key filter.")
    parser.add_argument("--top-k", type=int, default=5, help="Top results to print when querying.")
    return parser.parse_args()


def _peak_rss_mb() -> float:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)


def main() -> None:
    from app.core.config import get_settings
    from app.db.session import SessionLocal
    from app.services.rag_embeddings import LocalEmbeddingService
    from app.services.rag_ingestion import RagIngestionService
    from app.services.rag_retrieval import RagRetrievalQuery, RagRetrievalService

    args = _parse_args()
    settings = get_settings()
    if args.device is not None or args.offline:
        settings = settings.model_copy(
            update={
                "rag_embedding_device": args.device or settings.rag_embedding_device,
                "rag_embedding_local_files_only": (
                    args.offline or settings.rag_embedding_local_files_only
                ),
            }
        )

    embedding_service = LocalEmbeddingService(settings=settings)
    output: dict[str, object] = {}

    with SessionLocal() as session:
        if not args.skip_ingest:
            ingest_service = RagIngestionService(
                session,
                settings=settings,
                embedding_service=embedding_service,
            )
            summary = ingest_service.ingest_corpus(
                limit=args.limit,
                reprocess=args.reprocess,
            )
            session.commit()
            output["ingestion"] = asdict(summary)

        if args.query:
            retrieval_service = RagRetrievalService(
                session,
                settings=settings,
                embedding_service=embedding_service,
            )
            result = retrieval_service.retrieve(
                RagRetrievalQuery(
                    query=args.query,
                    top_k=args.top_k,
                    company=args.company,
                    event_category=args.category,
                    source_key=args.source_key,
                )
            )
            output["retrieval"] = {
                "query": result.query,
                "ranking_strategy": result.ranking_strategy,
                "semantic_candidate_count": result.semantic_candidate_count,
                "lexical_candidate_count": result.lexical_candidate_count,
                "results": [
                    {
                        "document_key": row.document_key,
                        "source_kind": row.source_kind,
                        "source_key": row.source_key,
                        "event_category": row.event_category,
                        "title": row.title,
                        "semantic_score": row.semantic_score,
                        "lexical_score": row.lexical_score,
                        "combined_score": row.combined_score,
                        "channels": row.retrieval_channels,
                        "canonical_url": row.canonical_url,
                        "published_at_utc": (
                            row.published_at_utc.isoformat() if row.published_at_utc else None
                        ),
                        "passage_excerpt": row.passage_text[:220],
                    }
                    for row in result.results
                ],
                "boundary_note": result.boundary_note,
            }

    output["peak_rss_mb"] = _peak_rss_mb()
    output["model_loaded"] = embedding_service.is_loaded
    print(json.dumps(output, indent=2, default=str))


if __name__ == "__main__":
    main()
