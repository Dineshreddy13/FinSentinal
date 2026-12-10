from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.schemas import FinancialEventDetailResponse, PaginatedEventsResponse
from app.db.session import get_db
from app.services.read_queries import ResearchQueryService

router = APIRouter(prefix="/events", tags=["events"])


def _get_query_service() -> ResearchQueryService:
    return ResearchQueryService()


@router.get("", response_model=PaginatedEventsResponse)
def list_events(
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[ResearchQueryService, Depends(_get_query_service)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
    category: Annotated[str | None, Query(max_length=64)] = None,
    needs_review: Annotated[bool | None, Query()] = None,
    resolution_status: Annotated[str | None, Query(max_length=32)] = None,
) -> PaginatedEventsResponse:
    """Return paginated deduplicated financial events with affected entities and evidence."""
    return service.list_events(
        db,
        page=page,
        page_size=page_size,
        category=category,
        needs_review=needs_review,
        resolution_status=resolution_status,
    )


@router.get("/{event_id}", response_model=FinancialEventDetailResponse)
def get_event_detail(
    event_id: int,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[ResearchQueryService, Depends(_get_query_service)],
) -> FinancialEventDetailResponse:
    """Return full event details including entities, evidence articles, and fingerprint."""
    detail = service.get_event_detail(db, event_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Financial event not found"
        )
    return detail
