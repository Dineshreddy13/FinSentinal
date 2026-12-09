from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.services.health import check_health

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Health check response schema."""

    status: str
    app: str
    environment: str
    database: str
    pgvector_enabled: bool
    timestamp_utc: datetime
    detail: str | None = None


@router.get("/health", response_model=HealthResponse)
def get_health(
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthResponse:
    """Return service and database readiness without hiding failures."""
    report = check_health(db)
    if not report.is_healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status=report.status,
        app=settings.app_name,
        environment=settings.app_env,
        database=report.database,
        pgvector_enabled=report.pgvector_enabled,
        timestamp_utc=report.timestamp_utc,
        detail=report.detail,
    )
