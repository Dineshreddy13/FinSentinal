from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.schemas import PaginatedSentimentResponse, SentimentSummaryResponse
from app.db.session import get_db
from app.services.read_queries import ResearchQueryService

router = APIRouter(prefix="/sentiment", tags=["sentiment"])


def _get_query_service() -> ResearchQueryService:
    return ResearchQueryService()


@router.get("/summary", response_model=SentimentSummaryResponse)
def get_sentiment_summary(
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[ResearchQueryService, Depends(_get_query_service)],
    inference_version: Annotated[str | None, Query(max_length=32)] = None,
) -> SentimentSummaryResponse:
    """Return aggregated FinBERT predictions, segment splits, skip reasons, and eval boundary."""
    return service.get_sentiment_summary(db, inference_version=inference_version)


@router.get("", response_model=PaginatedSentimentResponse)
def list_sentiment_predictions(
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[ResearchQueryService, Depends(_get_query_service)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
    predicted_label: Annotated[str | None, Query(max_length=32)] = None,
    segment_type: Annotated[str | None, Query(max_length=32)] = None,
    status: Annotated[str | None, Query(max_length=48)] = None,
    inference_version: Annotated[str | None, Query(max_length=32)] = None,
) -> PaginatedSentimentResponse:
    """Return paginated FinBERT segment outputs preserving skipped states cleanly."""
    return service.list_sentiments(
        db,
        page=page,
        page_size=page_size,
        predicted_label=predicted_label,
        segment_type=segment_type,
        status=status,
        inference_version=inference_version,
    )
