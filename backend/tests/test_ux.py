"""Unit tests for the PHASE 11 UX module (no database required).

Run by the ``api`` CI job. Covers Pydantic validation (notification create,
preferences) and auth-gating. The behavioral flow (notifications CRUD, unread
count, preferences persistence, global search) is exercised against a real
database by ``ux_integration.py`` in the ``docker`` job.
"""
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.notifications import NotificationCreate, PreferencesData


def test_notification_create_validation():
    n = NotificationCreate(account_id=uuid4(), kind="warning", title="License expiring", body="Renew within 30 days")
    assert n.kind == "warning"
    with pytest.raises(ValueError):
        NotificationCreate(account_id=uuid4(), title="")
    with pytest.raises(ValueError):
        NotificationCreate(account_id=uuid4(), kind="critical", title="x")
    with pytest.raises(ValueError):
        NotificationCreate(account_id=uuid4(), title="x" * 201)


def test_preferences_validation():
    p = PreferencesData(language="en", theme="dark")
    assert p.language == "en" and p.theme == "dark"
    with pytest.raises(ValueError):
        PreferencesData(language="de", theme="light")
    with pytest.raises(ValueError):
        PreferencesData(language="fr", theme="blue")


def test_ux_routes_require_auth():
    for path in ("/api/v1/notifications", "/api/v1/notifications/unread-count",
                 "/api/v1/notifications/preferences", "/api/v1/search"):
        assert TestClient(app).get(path, params={"q": "x"} if "search" in path else None).status_code == 401, path
    assert TestClient(app).put("/api/v1/notifications/preferences").status_code == 401
