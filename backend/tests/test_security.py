"""Unit tests for the PHASE 12 security module (no database required).

Run by the ``api`` CI job (after the DevSecOps secret scan step). Covers
Pydantic validation (security event, secret, finding, sbom payloads) and
auth-gating. The behavioral flow (events, secrets, findings+resolve, sbom,
posture) is exercised against a real database by ``security_integration.py``.
"""
from uuid import uuid4
from datetime import date
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.security import SecurityEventData, SecretData, FindingData, SbomData


def test_security_event_validation():
    e = SecurityEventData(event_kind="failed_login_spike", severity="high", detail="15 failed logins in 60s")
    assert e.severity == "high"
    with pytest.raises(ValueError):
        SecurityEventData(event_kind="")
    with pytest.raises(ValueError):
        SecurityEventData(event_kind="x", severity="critical-danger")


def test_secret_validation():
    s = SecretData(key_name="STRIPE_API_KEY", kind="api_key", rotation_due_at=date(2027, 1, 1), owner_role="admin")
    assert s.kind == "api_key"
    with pytest.raises(ValueError):
        SecretData(key_name="", kind="api_key")
    with pytest.raises(ValueError):
        SecretData(key_name="x", kind="unknown_kind")


def test_finding_validation():
    f = FindingData(scanner="bandit", severity="medium", cve="CVE-2026-1234", component="requests==2.31.0")
    assert f.status == "open"
    with pytest.raises(ValueError):
        FindingData(scanner="", severity="low", component="x")
    with pytest.raises(ValueError):
        FindingData(scanner="x", severity="low", component="x", status="ignored")


def test_sbom_validation():
    b = SbomData(component="fastapi", version="0.110.0", license="MIT", supplier="Sebastian Ramirez")
    assert b.component == "fastapi"
    with pytest.raises(ValueError):
        SbomData(component="", version="1.0")


def test_security_routes_require_auth():
    for path in ("/api/v1/security/events", "/api/v1/security/secrets", "/api/v1/security/findings",
                 "/api/v1/security/sbom", "/api/v1/security/posture"):
        assert TestClient(app).get(path).status_code == 401, path
