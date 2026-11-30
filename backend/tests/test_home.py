"""Unit tests for the home page HTTP layer (GET /).

Deepens the original 9-line smoke test (200 + text/html + two substrings) with
verification of the document structure, locale, title, the main heading, and
the public/no-auth nature of the route. Pure (no DB, no auth) — runs in the
api job. TestClient(app).get(...) is used WITHOUT a context manager so the
lifespan (validate_runtime) is NOT triggered — these tests need no MFA key.
"""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


class TestHome:
    def test_home(self, client):
        response = client.get("/")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        assert "Rights360 Africa" in response.text
        assert "À développer" in response.text

    def test_content_type_is_html_with_utf8(self, client):
        response = client.get("/")
        ct = response.headers["content-type"]
        assert ct.startswith("text/html")
        assert "charset=utf-8" in ct

    def test_has_doctype(self, client):
        text = client.get("/").text.lower()
        assert text.lstrip().startswith("<!doctype html>")

    def test_html_lang_is_french(self, client):
        text = client.get("/").text
        assert '<html lang="fr">' in text

    def test_title_mentions_rights360_and_dsig(self, client):
        text = client.get("/").text
        assert "<title>Rights360 Africa | DSIG</title>" in text

    def test_main_heading_present(self, client):
        text = client.get("/").text
        assert "<h1>Gestion intelligente des droits d’auteur</h1>" in text

    def test_has_modules_marked_to_develop(self, client):
        # the home page lists the platform modules; several are flagged
        # 'À développer' (the roadmap cue)
        text = client.get("/").text
        assert text.count("À développer") >= 3

    def test_body_is_non_empty(self, client):
        text = client.get("/").text
        assert len(text) > 500

    def test_no_authorization_required(self, client):
        # the home page is a public marketing/landing page
        response = client.get("/")
        assert response.status_code == 200

    def test_returns_html_not_json(self, client):
        response = client.get("/")
        assert not response.headers["content-type"].startswith("application/json")
