"""Unit tests for the health/readiness HTTP layer (/healthz, /readyz).

Deepens the original smoke test (/healthz 200 + body) with content-type
verification + full coverage of /readyz (the readiness probe): success path
+ 503 on database error (SQLAlchemyError) + 503 on missing runtime config
(KeyError, e.g. RUNTIME_DB_PASSWORD absent). check_database is monkeypatched
on app.db so no database is needed. Pure (no DB) — runs in the api job.

Note: TestClient(app).get(...) is used WITHOUT a context manager, so the
lifespan (validate_runtime) is NOT triggered — these tests need no MFA key.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.main import app
from app import db as dbmod


@pytest.fixture
def client():
    return TestClient(app)


class TestHealthz:
    def test_health(self, client):
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "service": "rights360-api"}

    def test_health_content_type_is_json(self, client):
        response = client.get("/healthz")
        assert response.headers["content-type"].startswith("application/json")

    def test_health_no_auth_required(self, client):
        # /healthz is a public liveness probe — no Authorization header needed
        response = client.get("/healthz")
        assert response.status_code == 200

    def test_health_body_has_status_and_service(self, client):
        body = client.get("/healthz").json()
        assert set(body.keys()) == {"status", "service"}
        assert body["status"] == "ok"


class TestReadyz:
    def test_ready_ok_when_database_reachable(self, client, monkeypatch):
        monkeypatch.setattr(dbmod, "check_database", lambda: None)
        response = client.get("/readyz")
        assert response.status_code == 200
        assert response.json() == {"status": "ready"}

    def test_ready_503_on_database_error(self, client, monkeypatch):
        monkeypatch.setattr(dbmod, "check_database",
                            lambda: (_ for _ in ()).throw(SQLAlchemyError()))
        response = client.get("/readyz")
        assert response.status_code == 503
        assert response.json()["detail"] == "Database unavailable"

    def test_ready_503_on_missing_runtime_password(self, client, monkeypatch):
        # KeyError is raised by get_engine when RUNTIME_DB_PASSWORD is absent
        monkeypatch.setattr(dbmod, "check_database",
                            lambda: (_ for _ in ()).throw(KeyError("RUNTIME_DB_PASSWORD")))
        response = client.get("/readyz")
        assert response.status_code == 503
        assert response.json()["detail"] == "Database unavailable"

    def test_ready_content_type_is_json(self, client, monkeypatch):
        monkeypatch.setattr(dbmod, "check_database", lambda: None)
        response = client.get("/readyz")
        assert response.headers["content-type"].startswith("application/json")
