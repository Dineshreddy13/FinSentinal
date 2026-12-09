from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session


@dataclass(frozen=True, slots=True)
class HealthReport:
    """Result of evaluating application and database readiness."""

    status: str
    database: str
    pgvector_enabled: bool
    timestamp_utc: datetime
    detail: str | None = None

    @property
    def is_healthy(self) -> bool:
        return self.status == "ok"


def check_health(db: Session) -> HealthReport:
    """Verify live PostgreSQL connectivity and pgvector availability."""
    now_utc = datetime.now(UTC)
    try:
        db.execute(text("SELECT 1"))
        vector_row = db.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        ).scalar_one_or_none()
        pgvector_enabled = vector_row is not None
        return HealthReport(
            status="ok",
            database="connected",
            pgvector_enabled=pgvector_enabled,
            timestamp_utc=now_utc,
        )
    except SQLAlchemyError as exc:
        return HealthReport(
            status="degraded",
            database="unavailable",
            pgvector_enabled=False,
            timestamp_utc=now_utc,
            detail=str(exc.__class__.__name__),
        )
