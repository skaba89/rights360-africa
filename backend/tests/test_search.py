"""Unit tests for app.search — kind validation + response structure (no DB).

Covers the ``kind`` query-param validation (422 for unknown kinds, raised
BEFORE any DB access) and the response envelope structure (``query`` /
``results`` / ``total``) with ``tenant_transaction`` mocked. Pure (no DB) —
runs in the api job.
"""
import pytest
from fastapi import HTTPException

from app import search as search_mod


class TestRouterConfig:
    def test_prefix(self):
        assert search_mod.router.prefix == "/api/v1/search"

    def test_tags(self):
        assert "search" in search_mod.router.tags

    def test_has_search_route(self):
        # route paths include the router prefix, so the search endpoint is
        # registered at /api/v1/search (prefix + empty path).
        paths = [r.path for r in search_mod.router.routes]
        assert "/api/v1/search" in paths


class TestKindValidation:
    def _call(self, kind):
        resp = type("R", (), {"headers": {}})()
        return search_mod.search(response=resp, q="x", kind=kind, limit=20,
                                 identity={"organization_id": "org-1"})

    def test_rejects_unknown_kind(self):
        with pytest.raises(HTTPException) as exc:
            self._call("invalid")
        assert exc.value.status_code == 422

    def test_rejects_empty_kind(self):
        # empty string is not in the allowed set
        with pytest.raises(HTTPException) as exc:
            self._call("")
        assert exc.value.status_code == 422

    def test_rejects_plural_typo(self):
        with pytest.raises(HTTPException) as exc:
            self._call("artist")
        assert exc.value.status_code == 422

    def test_rejects_uppercase(self):
        # kind is case-sensitive
        with pytest.raises(HTTPException) as exc:
            self._call("Artists")
        assert exc.value.status_code == 422


class TestSearchResponse:
    def _mock_tenant(self, monkeypatch, artists=None, works=None, operators=None):
        class _Mappings:
            def __init__(self, rows): self._rows = rows or []
            def all(self): return self._rows
        class _Result:
            def __init__(self, rows): self._m = _Mappings(rows)
            def mappings(self): return self._m
        class _Conn:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def execute(self, stmt, params=None):
                s = str(stmt)
                if "artists" in s.lower(): return _Result(artists)
                if "works" in s.lower() and "operators" not in s.lower(): return _Result(works)
                if "operators" in s.lower(): return _Result(operators)
                return _Result([])
        import contextlib
        @contextlib.contextmanager
        def _txn(org):
            yield _Conn()
        monkeypatch.setattr(search_mod, "tenant_transaction", _txn)

    def test_all_returns_three_buckets(self, monkeypatch):
        self._mock_tenant(monkeypatch,
                          artists=[{"id": "a1"}], works=[{"id": "w1"}], operators=[{"id": "o1"}])
        resp = type("R", (), {"headers": {}})()
        out = search_mod.search(response=resp, q="x", kind="all", limit=20,
                                identity={"organization_id": "org-1"})
        assert set(out.keys()) == {"query", "results", "total"}
        assert set(out["results"].keys()) == {"artists", "works", "operators"}
        assert out["total"] == 3
        assert out["query"] == "x"

    def test_artists_only_skips_works_and_operators(self, monkeypatch):
        self._mock_tenant(monkeypatch,
                          artists=[{"id": "a1"}, {"id": "a2"}],
                          works=[{"id": "should-not-appear"}],
                          operators=[{"id": "should-not-appear"}])
        resp = type("R", (), {"headers": {}})()
        out = search_mod.search(response=resp, q="x", kind="artists", limit=20,
                                identity={"organization_id": "org-1"})
        assert len(out["results"]["artists"]) == 2
        assert out["results"]["works"] == []
        assert out["results"]["operators"] == []
        assert out["total"] == 2

    def test_empty_results_total_zero(self, monkeypatch):
        self._mock_tenant(monkeypatch)
        resp = type("R", (), {"headers": {}})()
        out = search_mod.search(response=resp, q="zzz", kind="all", limit=20,
                                identity={"organization_id": "org-1"})
        assert out["total"] == 0

    def test_sets_no_store_cache_control(self, monkeypatch):
        self._mock_tenant(monkeypatch)
        resp = type("R", (), {"headers": {}})()
        search_mod.search(response=resp, q="x", kind="all", limit=20,
                          identity={"organization_id": "org-1"})
        assert resp.headers.get("Cache-Control") == "no-store"
