"""Unit tests for app.analytics — COUNTS static SQL + router config + 401 gate.

Deepens the original 8-line smoke test (/summary 401 + portal references) with
verification of the COUNTS static-SQL registry (the read-only datasets behind
the summary endpoint) + the router configuration. The COUNTS guard is a
security-relevant check: analytics SQL must be single SELECT statements with
no statement stacking (a guard against SQL-injection regressions if a future
edit concatenates user input). Pure (no DB) — runs in the api job.
"""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.analytics import COUNTS, router


EXPECTED_COUNTS_KEYS = {"artists", "works", "licenses", "field_control", "media"}


def test_analytics_routes():
    client = TestClient(app)
    assert client.get("/api/v1/analytics/summary").status_code == 401
    assert 'id="analytics-workspace" hidden' in client.get("/portal").text
    assert "/api/v1/analytics/summary" in client.get("/portal.js").text


class TestCountsRegistry:
    def test_has_expected_dataset_keys(self):
        assert set(COUNTS.keys()) == EXPECTED_COUNTS_KEYS

    def test_each_value_is_nonempty_string(self):
        for key, sql in COUNTS.items():
            assert isinstance(sql, str), f"{key} is not a str"
            assert sql.strip() != "", f"{key} is empty"

    def test_each_value_is_a_select_statement(self):
        for key, sql in COUNTS.items():
            assert sql.strip().upper().startswith("SELECT"), f"{key} is not a SELECT"

    def test_no_statement_stacking(self):
        # guard against SQL-injection regressions: no ';' (no stacked statements)
        for key, sql in COUNTS.items():
            assert ";" not in sql, f"{key} contains a semicolon (stacking risk)"

    def test_no_dml_or_ddl_verbs(self):
        # analytics is read-only — none of the datasets may mutate the schema
        forbidden = ("DELETE ", "UPDATE ", "INSERT ", "DROP ", "TRUNCATE ", "ALTER ")
        for key, sql in COUNTS.items():
            up = " " + sql.upper() + " "
            for word in forbidden:
                assert word not in up, f"{key} contains forbidden verb {word.strip()}"

    def test_each_query_counts_something(self):
        # every dataset is a count-style aggregation
        for key, sql in COUNTS.items():
            assert "count(" in sql.lower(), f"{key} is not a count query"


class TestRouterConfig:
    def test_prefix(self):
        assert router.prefix == "/api/v1/analytics"

    def test_tags(self):
        assert "analytics" in router.tags

    def test_summary_route_registered(self):
        # FastAPI stores the route path WITH the router prefix applied, so the
        # path is "/api/v1/analytics/summary" (not the bare "/summary").
        routes = [r for r in router.routes
                  if getattr(r, "path", None) == "/api/v1/analytics/summary"]
        assert len(routes) == 1
        assert "GET" in routes[0].methods


class TestSummaryEndpointGate:
    def test_unauthenticated_returns_401(self):
        response = TestClient(app).get("/api/v1/analytics/summary")
        assert response.status_code == 401

    def test_unauthenticated_response_is_json(self):
        response = TestClient(app).get("/api/v1/analytics/summary")
        assert response.headers["content-type"].startswith("application/json")

    def test_unauthenticated_response_has_detail(self):
        # FastAPI HTTPException(401) carries a detail body
        response = TestClient(app).get("/api/v1/analytics/summary")
        body = response.json()
        assert "detail" in body
