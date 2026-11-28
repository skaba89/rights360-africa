"""Unit tests for the PHASE 10 interop module (no database required).

Run by the ``api`` CI job. Covers Pydantic validation (partner, webhook) and
auth-gating. The behavioral flow (CSV import, reports, partners, webhooks,
export, standards) is exercised against a real database by
``interop_integration.py`` in the ``docker`` job.
"""
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.interop import PartnerData, WebhookData


def test_partner_validation():
    p = PartnerData(name="ACUM", api_version="v2", base_url="https://acum.example/api",
                    standard="wipo_connect", active=False)
    assert p.api_version == "v2"
    with pytest.raises(ValueError):
        PartnerData(name="", api_version="v1")
    with pytest.raises(ValueError):
        PartnerData(name="x", api_version="v3")
    with pytest.raises(ValueError):
        PartnerData(name="x", standard="iso")


def test_webhook_validation():
    w = WebhookData(event="artist.created", target_url="https://hook.example/cb",
                    secret="a-very-long-secret-16")
    assert w.event == "artist.created"
    with pytest.raises(ValueError):
        WebhookData(event="unknown.event", target_url="https://x", secret="1234567890123456")
    with pytest.raises(ValueError):
        WebhookData(event="artist.created", target_url="http://insecure", secret="1234567890123456")
    with pytest.raises(ValueError):
        WebhookData(event="artist.created", target_url="https://x", secret="short")


def test_interop_routes_require_auth():
    for path in ("/api/v1/interop/imports/reports", "/api/v1/interop/exports/artists.csv",
                 "/api/v1/interop/partners", "/api/v1/interop/webhooks", "/api/v1/interop/standards"):
        assert TestClient(app).get(path).status_code == 401, path
    assert TestClient(app).post("/api/v1/interop/imports/csv").status_code == 401
