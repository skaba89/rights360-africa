"""Unit tests for app.bootstrap_seed — admin bootstrap validation (no DB).

Covers the pure validation surface of ``bootstrap_admin`` (email/password/
org_slug/org_name checks raise ``ValueError`` BEFORE any DB access) and the
``main`` env-var guards (``RIGHTS360_DEV_BOOTSTRAP`` opt-in, required EMAIL +
ORG_SLUG). The DB insert path is left to the integration suite. Pure (no DB) —
runs in the api job.
"""
import pytest

from app.bootstrap_seed import bootstrap_admin, main


class TestBootstrapAdminEmail:
    def test_rejects_empty(self):
        with pytest.raises(ValueError, match="email"):
            bootstrap_admin(email="", password="x" * 20, org_slug="ok", org_name="Ok")

    def test_rejects_missing_at(self):
        with pytest.raises(ValueError, match="email"):
            bootstrap_admin(email="notanemail", password="x" * 20, org_slug="ok", org_name="Ok")

    def test_rejects_too_long(self):
        local = "a" * 250
        with pytest.raises(ValueError, match="email"):
            bootstrap_admin(email=f"{local}@x.com", password="x" * 20, org_slug="ok", org_name="Ok")

    def test_strips_and_lowercases(self, monkeypatch):
        # valid email with surrounding whitespace + uppercase must not raise on
        # the validation gate (it would then hit the DB and fail there; we patch
        # get_engine to avoid a real connection).
        import app.bootstrap_seed as bs
        class _FakeConn:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def execute(self, stmt, params=None):
                # first INSERT returns an org id; subsequent return None/scalar
                class _R:
                    def scalar_one_or_none(self): return "org-id"
                return _R()
        class _FakeEngine:
            def begin(self): return _FakeConn()
        monkeypatch.setattr(bs, "get_engine", lambda migration=True: _FakeEngine())
        monkeypatch.setattr(bs, "hasher", type("H", (), {"hash": staticmethod(lambda p: "hash")})())
        result = bootstrap_admin(email="  Admin@Example.COM  ", password="x" * 20,
                                 org_slug="ok", org_name="Ok")
        assert result["email"] == "admin@example.com"


class TestBootstrapAdminPassword:
    def test_rejects_too_short(self):
        with pytest.raises(ValueError, match="Password"):
            bootstrap_admin(email="a@b.com", password="x" * 11, org_slug="ok", org_name="Ok")

    def test_rejects_empty(self):
        with pytest.raises(ValueError, match="Password"):
            bootstrap_admin(email="a@b.com", password="", org_slug="ok", org_name="Ok")

    def test_rejects_too_long(self):
        with pytest.raises(ValueError, match="Password"):
            bootstrap_admin(email="a@b.com", password="x" * 257, org_slug="ok", org_name="Ok")

    def test_accepts_min_length(self, monkeypatch):
        import app.bootstrap_seed as bs
        class _R:
            def scalar_one_or_none(self): return "org-id"
        class _FakeConn:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def execute(self, stmt, params=None): return _R()
        monkeypatch.setattr(bs, "get_engine", lambda migration=True: type("E", (), {"begin": lambda self: _FakeConn()})())
        monkeypatch.setattr(bs, "hasher", type("H", (), {"hash": staticmethod(lambda p: "hash")})())
        bootstrap_admin(email="a@b.com", password="x" * 12, org_slug="ok", org_name="Ok")


class TestBootstrapAdminOrgSlug:
    def test_rejects_empty(self):
        with pytest.raises(ValueError, match="slug"):
            bootstrap_admin(email="a@b.com", password="x" * 20, org_slug="", org_name="Ok")

    def test_rejects_too_long(self):
        with pytest.raises(ValueError, match="slug"):
            bootstrap_admin(email="a@b.com", password="x" * 20, org_slug="x" * 101, org_name="Ok")


class TestBootstrapAdminOrgName:
    def test_rejects_empty(self):
        with pytest.raises(ValueError, match="name"):
            bootstrap_admin(email="a@b.com", password="x" * 20, org_slug="ok", org_name="")

    def test_rejects_too_long(self):
        with pytest.raises(ValueError, match="name"):
            bootstrap_admin(email="a@b.com", password="x" * 20, org_slug="ok", org_name="x" * 201)


class TestMainEnvGuards:
    def test_refuses_without_opt_in(self, monkeypatch):
        monkeypatch.delenv("RIGHTS360_DEV_BOOTSTRAP", raising=False)
        with pytest.raises(SystemExit, match="RIGHTS360_DEV_BOOTSTRAP"):
            main()

    def test_refuses_with_wrong_opt_in(self, monkeypatch):
        monkeypatch.setenv("RIGHTS360_DEV_BOOTSTRAP", "0")
        with pytest.raises(SystemExit):
            main()

    def test_requires_email_and_slug(self, monkeypatch):
        monkeypatch.setenv("RIGHTS360_DEV_BOOTSTRAP", "1")
        monkeypatch.delenv("RIGHTS360_BOOTSTRAP_EMAIL", raising=False)
        monkeypatch.delenv("RIGHTS360_BOOTSTRAP_ORG_SLUG", raising=False)
        with pytest.raises(SystemExit, match="required"):
            main()

    def test_requires_slug_when_email_present(self, monkeypatch):
        monkeypatch.setenv("RIGHTS360_DEV_BOOTSTRAP", "1")
        monkeypatch.setenv("RIGHTS360_BOOTSTRAP_EMAIL", "a@b.com")
        monkeypatch.delenv("RIGHTS360_BOOTSTRAP_ORG_SLUG", raising=False)
        with pytest.raises(SystemExit, match="required"):
            main()
