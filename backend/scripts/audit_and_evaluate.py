"""Manual Milestone 12 script: sync NIFTY 50 registry, run coverage audit & live agent eval.

Run explicitly from `backend/`:
    uv run python scripts/audit_and_evaluate.py
    uv run python scripts/audit_and_evaluate.py --model qwen2.5-coder:3b --skip-eval
"""

import argparse
import asyncio
import json
import resource
import sys
from pathlib import Path
from time import perf_counter

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="FinSentinel Milestone 12 NIFTY 50 coverage audit & agent evaluation."
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Optional already-installed Ollama model name (defaults to OLLAMA_MODEL setting).",
    )
    parser.add_argument(
        "--skip-eval",
        action="store_true",
        help="Only sync NIFTY 50 entities and generate coverage report without running Ollama.",
    )
    return parser.parse_args()


def _peak_rss_mb() -> float:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)


async def _run_all(args: argparse.Namespace) -> None:
    from app.api.schemas_portfolio import HoldingInput, PortfolioCreateRequest
    from app.core.config import get_settings
    from app.db.repositories.events import EventRepository
    from app.db.repositories.portfolios import PortfolioRepository
    from app.db.session import SessionLocal
    from app.services.agent_evaluation import AgentEvaluationHarness
    from app.services.agents.orchestrator import MultiAgentOrchestrator
    from app.services.knowledge_coverage import KnowledgeCoverageService
    from app.services.portfolio_exposure import PortfolioManagementService
    from app.services.rag_embeddings import LocalEmbeddingService

    settings = get_settings()
    if args.model:
        settings = settings.model_copy(update={"ollama_model": args.model})
    settings = settings.model_copy(update={"rag_embedding_local_files_only": True})

    t_start = perf_counter()
    docs_dir = REPO_ROOT / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    # 1. Sync expanded NIFTY 50 canonical registry idempotently & generate coverage report.
    with SessionLocal() as session:
        synced_entities, synced_aliases = EventRepository().seed_entities(session)
        session.commit()

        coverage_report = KnowledgeCoverageService(settings=settings).build_coverage_report(session)

    coverage_path = docs_dir / "knowledge_coverage_report.json"
    coverage_path.write_text(
        coverage_report.model_dump_json(indent=2),
        encoding="utf-8",
    )

    output_summary: dict[str, object] = {
        "registry_sync": {
            "entities_upserted": synced_entities,
            "aliases_upserted": synced_aliases,
            "active_companies_in_db": coverage_report.db_active_company_count,
            "regulators_in_db": coverage_report.db_regulator_count,
            "sufficient_coverage_count": coverage_report.sufficient_coverage_count,
            "insufficient_coverage_count": coverage_report.insufficient_coverage_count,
            "unresolved_mentions_count": coverage_report.unresolved_mentions_count,
            "coverage_report_path": str(coverage_path),
        }
    }

    if not args.skip_eval:
        embedding_service = LocalEmbeddingService(settings=settings)
        orchestrator = MultiAgentOrchestrator(
            settings=settings,
            session_factory=SessionLocal,
            embedding_service=embedding_service,
        )
        caps = await orchestrator.inspect_capabilities()
        if not caps.ollama_reachable or not caps.configured_model_installed:
            raise SystemExit(
                f"Configured Ollama model '{caps.configured_model}' unavailable locally "
                "(no auto-pull performed)."
            )

        portfolio_mgr = PortfolioManagementService()
        portfolio_repo = PortfolioRepository()
        eval_portfolio_id: int | None = None

        with SessionLocal() as session:
            existing = portfolio_repo.get_portfolio_by_name(session, "M12_EVAL_PORTFOLIO")
            if existing is not None:
                eval_portfolio_id = existing.id
            else:
                entities = {
                    e.canonical_key: e.id for e in portfolio_mgr.list_canonical_entities(session)
                }
                created = portfolio_mgr.create_portfolio(
                    session,
                    PortfolioCreateRequest(
                        name="M12_EVAL_PORTFOLIO",
                        description="Temporary academic evaluation portfolio (Milestone 12)",
                        base_currency="INR",
                        holdings=[
                            HoldingInput(entity_id=entities["NSE:HDFCBANK"], allocation_pct=40.0),
                            HoldingInput(entity_id=entities["NSE:INFY"], allocation_pct=35.0),
                            HoldingInput(entity_id=entities["NSE:RELIANCE"], allocation_pct=25.0),
                        ],
                    ),
                )
                eval_portfolio_id = created.id

        try:
            harness = AgentEvaluationHarness(
                orchestrator,
                model_name=caps.configured_model,
                orchestrator_version=settings.assistant_orchestrator_version,
            )
            eval_report, template_items = await harness.run_evaluation(
                portfolio_id=eval_portfolio_id
            )
        finally:
            if eval_portfolio_id is not None:
                with SessionLocal() as session:
                    try:
                        portfolio_mgr.delete_portfolio(session, eval_portfolio_id)
                    except Exception:
                        pass

        eval_report_path = docs_dir / "agent_evaluation_report.json"
        eval_report_path.write_text(
            eval_report.model_dump_json(indent=2),
            encoding="utf-8",
        )
        template_path = docs_dir / "assistant_eval_template.json"
        template_path.write_text(
            json.dumps([t.model_dump(mode="json") for t in template_items], indent=2),
            encoding="utf-8",
        )

        output_summary["evaluation"] = {
            "model_name": eval_report.model_name,
            "total_scenarios": eval_report.total_scenarios,
            "measured_intent_match_count": eval_report.measured_intent_match_count,
            "measured_intent_match_rate": eval_report.measured_intent_match_rate,
            "measured_routing_match_count": eval_report.measured_routing_match_count,
            "measured_routing_match_rate": eval_report.measured_routing_match_rate,
            "measured_citation_validity_count": eval_report.measured_citation_validity_count,
            "measured_citation_validity_rate": eval_report.measured_citation_validity_rate,
            "measured_abstention_pass_count": eval_report.measured_abstention_pass_count,
            "measured_abstention_applicable_count": (
                eval_report.measured_abstention_applicable_count
            ),
            "measured_advice_refusal_pass_count": eval_report.measured_advice_refusal_pass_count,
            "measured_advice_refusal_applicable_count": (
                eval_report.measured_advice_refusal_applicable_count
            ),
            "mean_latency_ms": eval_report.mean_latency_ms,
            "max_latency_ms": eval_report.max_latency_ms,
            "human_annotated_count": eval_report.human_annotated_count,
            "human_unannotated_count": eval_report.human_unannotated_count,
            "human_measured_relevance_accuracy": eval_report.human_measured_relevance_accuracy,
            "eval_report_path": str(eval_report_path),
            "eval_template_path": str(template_path),
        }

    output_summary["duration_seconds"] = round(perf_counter() - t_start, 2)
    output_summary["peak_rss_mb"] = _peak_rss_mb()
    print(json.dumps(output_summary, indent=2, ensure_ascii=False))


def main() -> None:
    args = _parse_args()
    asyncio.run(_run_all(args))


if __name__ == "__main__":
    main()
