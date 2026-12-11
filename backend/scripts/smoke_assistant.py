"""Manual live smoke test for Milestone 11 Multi-Agent Architecture & Ollama Orchestration.

Uses an ALREADY installed local Ollama model (never pulls/downloads models automatically).
Run explicitly from `backend/`:
    uv run python scripts/smoke_assistant.py
    uv run python scripts/smoke_assistant.py --model qwen2.5-coder:3b
"""

import argparse
import asyncio
import json
import resource
import sys
from pathlib import Path
from time import perf_counter

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="FinSentinel live local Ollama multi-agent verification script."
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Optional already-installed Ollama model name (defaults to OLLAMA_MODEL setting).",
    )
    parser.add_argument(
        "--keep-portfolio",
        action="store_true",
        help="Keep the temporary smoke-test portfolio instead of deleting it on exit.",
    )
    return parser.parse_args()


def _peak_rss_mb() -> float:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)


async def _run_smoke(args: argparse.Namespace) -> None:
    from app.api.schemas_portfolio import HoldingInput, PortfolioCreateRequest
    from app.core.config import get_settings
    from app.db.repositories.portfolios import PortfolioRepository
    from app.db.session import SessionLocal
    from app.services.agents.contracts import AssistantQueryRequest
    from app.services.agents.orchestrator import MultiAgentOrchestrator
    from app.services.portfolio_exposure import PortfolioManagementService
    from app.services.rag_embeddings import LocalEmbeddingService

    settings = get_settings()
    if args.model:
        settings = settings.model_copy(update={"ollama_model": args.model})
    # Offline local HF embedding cache cleanly reused without network round-trips.
    settings = settings.model_copy(update={"rag_embedding_local_files_only": True})

    embedding_service = LocalEmbeddingService(settings=settings)
    orchestrator = MultiAgentOrchestrator(
        settings=settings,
        session_factory=SessionLocal,
        embedding_service=embedding_service,
    )

    caps = await orchestrator.inspect_capabilities()
    if not caps.ollama_reachable or not caps.configured_model_installed:
        print(
            json.dumps(
                {
                    "error": "Configured Ollama model unavailable locally (never auto-pulling).",
                    "capabilities": caps.model_dump(mode="json"),
                },
                indent=2,
            )
        )
        raise SystemExit(1)

    portfolio_mgr = PortfolioManagementService()
    portfolio_repo = PortfolioRepository()
    created_portfolio_id: int | None = None

    with SessionLocal() as session:
        existing = portfolio_repo.get_portfolio_by_name(session, "M11_SMOKE_PORTFOLIO")
        if existing is not None:
            created_portfolio_id = existing.id
        else:
            entities = {
                e.canonical_key: e.id for e in portfolio_mgr.list_canonical_entities(session)
            }
            holdings = [
                HoldingInput(entity_id=entities["NSE:HDFCBANK"], allocation_pct=40.0),
                HoldingInput(entity_id=entities["NSE:INFY"], allocation_pct=35.0),
                HoldingInput(entity_id=entities["NSE:RELIANCE"], allocation_pct=25.0),
            ]
            created = portfolio_mgr.create_portfolio(
                session,
                PortfolioCreateRequest(
                    name="M11_SMOKE_PORTFOLIO",
                    description="Temporary academic NIFTY 50 portfolio for Milestone 11 smoke test",
                    base_currency="INR",
                    holdings=holdings,
                ),
            )
            created_portfolio_id = created.id

    questions = [
        ("rbi_announcements", "Analyze recent RBI announcements.", None),
        ("infosys_sentiment", "What is the sentiment around Infosys?", None),
        ("hdfc_events", "Explain recent events affecting HDFC Bank.", None),
        (
            "portfolio_exposure",
            "Analyze the exposure of my selected portfolio.",
            created_portfolio_id,
        ),
        ("portfolio_risk", "Assess my portfolio risk.", created_portfolio_id),
        (
            "reliance_summary",
            "Summarize the latest financial information about Reliance.",
            None,
        ),
    ]

    results_report: list[dict[str, object]] = []
    t_total_start = perf_counter()
    try:
        for label, query_text, pid in questions:
            res = await orchestrator.execute_query(
                AssistantQueryRequest(query=query_text, portfolio_id=pid)
            )
            results_report.append(
                {
                    "case": label,
                    "query": res.query,
                    "portfolio_id": res.portfolio_id,
                    "trace_id": res.trace_id,
                    "duration_ms": res.duration_ms,
                    "intents": [i.value for i in res.intents],
                    "selected_agents": [a.value for a in res.selected_agents],
                    "agent_statuses": {k.value: v.value for k, v in res.agent_statuses.items()},
                    "evidence_count": len(res.evidence_references),
                    "response_grounded": res.response_grounded,
                    "warnings": res.warnings,
                    "limitations": res.limitations,
                    "final_response_excerpt": res.final_response[:500],
                    "sample_evidence_urls": [
                        ev.url for ev in res.evidence_references[:3] if ev.url
                    ],
                }
            )
    finally:
        if created_portfolio_id is not None and not args.keep_portfolio:
            with SessionLocal() as session:
                try:
                    portfolio_mgr.delete_portfolio(session, created_portfolio_id)
                except Exception:
                    pass

    summary = {
        "configured_model": caps.configured_model,
        "installed_models": caps.installed_models,
        "total_wall_seconds": round(perf_counter() - t_total_start, 2),
        "peak_rss_mb": _peak_rss_mb(),
        "cases": results_report,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))


def main() -> None:
    args = _parse_args()
    asyncio.run(_run_smoke(args))


if __name__ == "__main__":
    main()
