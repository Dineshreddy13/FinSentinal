from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.db.session import get_db
from app.main import app


class _HealthySession:
    """Minimal SQLAlchemy session stub returning expected scalar values."""

    def execute(self, statement):
        sql_text = str(statement)

        class _ScalarResult:
            def __init__(self, value):
                self._value = value

            def scalar_one_or_none(self):
                return self._value

        if "pg_extension" in sql_text:
            return _ScalarResult(1)
        return _ScalarResult(1)


class _UnavailableSession:
    """Minimal SQLAlchemy session stub raising an operational error."""

    def execute(self, statement):
        raise OperationalError("SELECT 1", {}, Exception("database unreachable"))


def test_health_returns_ok_when_database_is_reachable() -> None:
    def _override_db():
        yield _HealthySession()

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        response = client.get("/health")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["app"] == "FinSentinel"
    assert payload["database"] == "connected"
    assert payload["pgvector_enabled"] is True
    parsed_ts = datetime.fromisoformat(payload["timestamp_utc"])
    assert parsed_ts.tzinfo is not None
    assert parsed_ts.utcoffset() == UTC.utcoffset(parsed_ts)


def test_health_returns_503_when_database_is_unavailable() -> None:
    def _override_db():
        yield _UnavailableSession()

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        response = client.get("/health")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    payload = response.json()
    assert payload["status"] == "degraded"
    assert payload["database"] == "unavailable"
    assert payload["pgvector_enabled"] is False
    assert payload["detail"] == "OperationalError"
