from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.schemas import NewsArticleDetailResponse, PaginatedNewsResponse
from app.db.session import get_db
from app.services.read_queries import ResearchQueryService

router = APIRouter(prefix="/news", tags=["news"])


def _get_query_service() -> ResearchQueryService:
    return ResearchQueryService()


@router.get("", response_model=PaginatedNewsResponse)
def list_news(
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[ResearchQueryService, Depends(_get_query_service)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
    source: Annotated[str | None, Query(max_length=100)] = None,
    q: Annotated[str | None, Query(max_length=120)] = None,
) -> PaginatedNewsResponse:
    """Return paginated persisted news articles with optional source and text filters."""
    return service.list_news(
        db,
        page=page,
        page_size=page_size,
        source_key=source,
        query=q,
    )


@router.get("/{news_id}", response_model=NewsArticleDetailResponse)
def get_news_detail(
    news_id: int,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[ResearchQueryService, Depends(_get_query_service)],
) -> NewsArticleDetailResponse:
    """Return full article details, entities, linked events, and segment sentiment records."""
    detail = service.get_news_detail(db, news_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="News item not found")
    return detail
