from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.rag import get_embedding_service
from app.core.config import get_settings
from app.services.agents.contracts import (
    AssistantCapabilitiesResponse,
    AssistantQueryRequest,
    AssistantQueryResponse,
)
from app.services.agents.orchestrator import MultiAgentOrchestrator
from app.services.portfolio_exposure import PortfolioNotFoundError
from app.services.rag_embeddings import LocalEmbeddingService

router = APIRouter(prefix="/assistant", tags=["assistant"])


@lru_cache
def get_orchestrator() -> MultiAgentOrchestrator:
    """Return a cached MultiAgentOrchestrator sharing the lazy embedding service."""
    return MultiAgentOrchestrator(
        settings=get_settings(),
        embedding_service=get_embedding_service(),
    )


def get_orchestrator_dep(
    _: Annotated[LocalEmbeddingService, Depends(get_embedding_service)],
) -> MultiAgentOrchestrator:
    """FastAPI dependency returning the multi-agent orchestrator."""
    return get_orchestrator()


@router.get("/capabilities", response_model=AssistantCapabilitiesResponse)
async def get_assistant_capabilities(
    orchestrator: Annotated[MultiAgentOrchestrator, Depends(get_orchestrator_dep)],
) -> AssistantCapabilitiesResponse:
    """Inspect local Ollama availability, installed models, and allowlisted agents."""
    return await orchestrator.inspect_capabilities()


@router.post("/query", response_model=AssistantQueryResponse)
async def query_assistant(
    payload: AssistantQueryRequest,
    orchestrator: Annotated[MultiAgentOrchestrator, Depends(get_orchestrator_dep)],
) -> AssistantQueryResponse:
    """Orchestrate multi-agent financial research and return evidence-grounded output."""
    try:
        return await orchestrator.execute_query(payload)
    except PortfolioNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
