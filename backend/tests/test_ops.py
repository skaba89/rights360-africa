"""Unit tests for the PHASE 13 ops module (no database required).

Run by the ``api`` CI job. Covers Pydantic validation (health check, backup run
payloads) and auth-gating. The behavioral flow (live health ping, supervision
metrics, backup ledger, env config) is exercised against a real database by
``ops_integration.py``.
"""
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.ops import HealthCheckData, BackupRunData, ENV_PORTS


def test_health_check_validation():
    h = HealthCheckData(component="database", status="ok", detail="pg up", latency_ms=12)
    assert h.component == "database"
    with pytest.raises(ValueError):
        HealthCheckData(component="unknown", status="ok")
    with pytest.raises(ValueError):
        HealthCheckData(component="api", status="unknown")
    with pytest.raises(ValueError):
        HealthCheckData(component="api", status="ok", latency_ms=-1)


def test_backup_run_validation():
    b = BackupRunData(env="prod", kind="full", status="success", size_bytes=1024,
                      duration_seconds=30, checksum="a" * 64)
    assert b.env == "prod"
    with pytest.raises(ValueError):
        BackupRunData(env="staging", status="success")
    with pytest.raises(ValueError):
        BackupRunData(env="prod", status="success", checksum="short")


def test_env_ports():
    assert ENV_PORTS == {"dev": 8500, "rec": 8501, "prod": 8502}


def test_ops_routes_require_auth():
    for path in ("/api/v1/ops/health", "/api/v1/ops/supervision",
                 "/api/v1/ops/backups", "/api/v1/ops/env"):
        assert TestClient(app).get(path).status_code == 401, path
    assert TestClient(app).post("/api/v1/ops/health/check").status_code == 401
    assert TestClient(app).post("/api/v1/ops/backups").status_code == 401
