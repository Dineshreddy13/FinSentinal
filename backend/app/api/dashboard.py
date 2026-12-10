from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.schemas import DashboardSummaryResponse
from app.db.session import get_db
from app.services.read_queries import ResearchQueryService

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _get_query_service() -> ResearchQueryService:
    return ResearchQueryService()


@router.get("/summary", response_model=DashboardSummaryResponse)
def get_dashboard_summary(
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[ResearchQueryService, Depends(_get_query_service)],
    inference_version: Annotated[str | None, Query(max_length=32)] = None,
) -> DashboardSummaryResponse:
    """Return live counts, sentiment distribution, recent news/events, and ingestion state."""
    return service.get_dashboard_summary(db, inference_version=inference_version)
