"""Unit tests for the PHASE 9 data-warehouse module (no database required).

Run by the ``api`` CI job. Covers Pydantic validation (catalog entry) and
auth-gating. The behavioral flow (ETL pipelines, dimensions, facts, KPIs,
dashboard, catalog, export) is exercised against a real database by
``dw_integration.py`` in the ``docker`` job.
"""
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.dw import CatalogEntry, PIPELINES


def test_catalog_entry_validation():
    c = CatalogEntry(table_name="dw_fact_invoice", kind="fact", description="Invoiced amounts",
                     owner_role="manager", sensitivity="confidential")
    assert c.kind == "fact" and c.sensitivity == "confidential"
    with pytest.raises(ValueError):
        CatalogEntry(table_name="", kind="fact")
    with pytest.raises(ValueError):
        CatalogEntry(table_name="x" * 200, kind="fact")
    with pytest.raises(ValueError):
        CatalogEntry(table_name="x", kind="unknown")
    with pytest.raises(ValueError):
        CatalogEntry(table_name="x", kind="fact", sensitivity="top-secret")


def test_pipeline_names():
    assert PIPELINES == ("refresh_dimensions", "refresh_facts", "refresh_kpis")


def test_dw_routes_require_auth():
    for path in ("/api/v1/dw/pipelines/runs", "/api/v1/dw/dimensions/artist",
                 "/api/v1/dw/facts/invoice", "/api/v1/dw/kpis",
                 "/api/v1/dw/dashboard", "/api/v1/dw/catalog", "/api/v1/dw/export"):
        assert TestClient(app).get(path).status_code == 401, path
    # POST run requires auth + dw:run
    assert TestClient(app).post("/api/v1/dw/pipelines/refresh_dimensions/run").status_code == 401
