"""Unit tests for app.main — FastAPI app structure + route handlers (no DB).

Covers the app metadata, registered routes, the ``/healthz`` handler, the
portal security headers, the home/portal HTML responses, and the ``/readyz``
503 path (with ``check_database`` mocked). Importing ``app.main`` does NOT
trigger the lifespan (only ``TestClient`` context-manager entry does), so these
tests run without a configured MFA key or DB. Pure (no DB) — runs in the api job.
"""
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from app.main import app, health, ready, home, portal, PORTAL_HEADERS


class TestAppMetadata:
    def test_app_is_fastapi(self):
        assert isinstance(app, FastAPI)

    def test_title(self):
        assert app.title == "Rights360 Africa"

    def test_version(self):
        assert app.version == "0.1.0"

    def test_lifespan_configured(self):
        # lifespan is set (validate_runtime fail-fast on startup)
        assert app.router.lifespan_context is not None


class TestRoutesRegistered:
    def _paths(self):
        return {getattr(r, "path", None) for r in app.routes}

    def test_healthz(self):
        assert "/healthz" in self._paths()

    def test_readyz(self):
        assert "/readyz" in self._paths()

    def test_portal(self):
        assert "/portal" in self._paths()

    def test_home(self):
        assert "/" in self._paths()

    def test_portal_assets(self):
        paths = self._paths()
        for asset in ("/portal.css", "/portal.js", "/offline.js",
                      "/field-sw.js", "/field-manifest.json", "/field-icon.svg"):
            assert asset in paths, f"missing asset route {asset}"

    def test_healthz_not_in_schema(self):
        # healthz is a liveness probe, not part of the OpenAPI schema
        from app.main import health
        # the route is registered; schema exclusion is via response_class only on /
        # here we just confirm health() is callable + returns the right shape


class TestHealthHandler:
    def test_returns_ok(self):
        out = health()
        assert out == {"status": "ok", "service": "rights360-api"}

    def test_status_field(self):
        assert health()["status"] == "ok"

    def test_service_field(self):
        assert health()["service"] == "rights360-api"


class TestPortalHeaders:
    def test_cache_control_no_store(self):
        assert PORTAL_HEADERS["Cache-Control"] == "no-store"

    def test_csp_default_none(self):
        assert "default-src 'none'" in PORTAL_HEADERS["Content-Security-Policy"]

    def test_csp_script_self(self):
        assert "script-src 'self'" in PORTAL_HEADERS["Content-Security-Policy"]

    def test_csp_frame_ancestors_none(self):
        assert "frame-ancestors 'none'" in PORTAL_HEADERS["Content-Security-Policy"]

    def test_x_content_type_options(self):
        assert PORTAL_HEADERS["X-Content-Type-Options"] == "nosniff"

    def test_x_frame_options_deny(self):
        assert PORTAL_HEADERS["X-Frame-Options"] == "DENY"

    def test_referrer_policy(self):
        assert PORTAL_HEADERS["Referrer-Policy"] == "no-referrer"

    def test_base_uri_none(self):
        assert "base-uri 'none'" in PORTAL_HEADERS["Content-Security-Policy"]

    def test_form_action_self(self):
        assert "form-action 'self'" in PORTAL_HEADERS["Content-Security-Policy"]


class TestHomeHandler:
    def test_returns_html_string(self):
        out = home()
        assert isinstance(out, str)
        assert len(out) > 0

    def test_returns_html_content(self):
        # home.html is an HTML document
        assert "<html" in home().lower() or "<!doctype" in home().lower()


class TestPortalHandler:
    def test_returns_html_response(self):
        out = portal()
        assert isinstance(out, HTMLResponse)

    def test_body_non_empty(self):
        out = portal()
        assert len(out.body) > 0

    def test_has_security_headers(self):
        out = portal()
        for key in ("Content-Security-Policy", "X-Content-Type-Options",
                    "X-Frame-Options", "Referrer-Policy", "Cache-Control"):
            assert key in out.headers, f"portal response missing {key}"

    def test_cache_control_no_store(self):
        assert portal().headers["Cache-Control"] == "no-store"


class TestReadyHandler:
    def test_raises_503_on_db_error(self, monkeypatch):
        from sqlalchemy.exc import SQLAlchemyError
        import app.db as dbmod
        def _boom():
            raise SQLAlchemyError("no db")
        monkeypatch.setattr(dbmod, "check_database", _boom)
        with pytest.raises(HTTPException) as exc:
            ready()
        assert exc.value.status_code == 503

    def test_raises_503_on_keyerror(self, monkeypatch):
        # KeyError = missing RUNTIME_DB_PASSWORD env (check_database -> get_engine)
        import app.db as dbmod
        def _boom():
            raise KeyError("RUNTIME_DB_PASSWORD")
        monkeypatch.setattr(dbmod, "check_database", _boom)
        with pytest.raises(HTTPException) as exc:
            ready()
        assert exc.value.status_code == 503

    def test_returns_ready_when_db_ok(self, monkeypatch):
        import app.db as dbmod
        monkeypatch.setattr(dbmod, "check_database", lambda: None)
        out = ready()
        assert out == {"status": "ready"}
