"""Unit tests for app.provision_runtime — password validation + role provisioning.

Covers the password validation gate (``>= 24 chars`` + ``distinct from
POSTGRES_PASSWORD`` -> ``RuntimeError`` before any DB access) and the full
provisioning flow with ``psycopg.connect`` mocked (role creation/alteration,
REVOKE CREATE, GRANT USAGE). Pure (no DB) — runs in the api job.
"""
import pytest

from app import provision_runtime


class TestPasswordValidation:
    def test_rejects_too_short(self, monkeypatch):
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "short")
        monkeypatch.setenv("POSTGRES_PASSWORD", "distinct-but-long-enough-pw")
        with pytest.raises(RuntimeError, match="24 characters"):
            provision_runtime.main()

    def test_rejects_same_as_postgres(self, monkeypatch):
        same = "same-password-both-roles-123456"
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", same)
        monkeypatch.setenv("POSTGRES_PASSWORD", same)
        with pytest.raises(RuntimeError, match="distinct"):
            provision_runtime.main()

    def test_rejects_exactly_23_chars(self, monkeypatch):
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "x" * 23)
        monkeypatch.setenv("POSTGRES_PASSWORD", "distinct-but-long-enough-pw")
        with pytest.raises(RuntimeError, match="24 characters"):
            provision_runtime.main()


class TestProvisioningFlow:
    def _run_with_mock_connect(self, monkeypatch, role_exists=True):
        monkeypatch.setenv("RUNTIME_DB_PASSWORD", "valid-runtime-pw-123456789012")
        monkeypatch.setenv("POSTGRES_PASSWORD", "valid-postgres-pw-12345678901")
        calls = []
        class _Cursor:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def execute(self, stmt, params=None):
                calls.append(stmt if isinstance(stmt, str) else str(stmt))
                if "pg_roles" in str(stmt):
                    return None
                if role_exists and "SELECT 1 FROM pg_roles" in str(stmt):
                    # fetchone returns a row -> role exists -> no CREATE
                    return None
            def fetchone(self):
                return ("1",) if role_exists else None
        class _Conn:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def cursor(self): return _Cursor()
        monkeypatch.setattr(provision_runtime.psycopg, "connect",
                            lambda **kw: _Conn())
        provision_runtime.main()
        return calls

    def test_valid_password_does_not_raise(self, monkeypatch):
        calls = self._run_with_mock_connect(monkeypatch, role_exists=True)
        # ALTER ROLE always runs; CREATE ROLE only when role missing
        assert any("ALTER ROLE" in c for c in calls)

    def test_creates_role_when_missing(self, monkeypatch):
        calls = self._run_with_mock_connect(monkeypatch, role_exists=False)
        assert any("CREATE ROLE" in c for c in calls)
        assert any("ALTER ROLE" in c for c in calls)

    def test_revokes_create_on_public(self, monkeypatch):
        calls = self._run_with_mock_connect(monkeypatch)
        assert any("REVOKE CREATE ON SCHEMA public FROM PUBLIC" in c for c in calls)

    def test_grants_usage_to_runtime(self, monkeypatch):
        calls = self._run_with_mock_connect(monkeypatch)
        assert any("GRANT USAGE ON SCHEMA public TO rights360_runtime" in c for c in calls)

    def test_role_has_no_privileges(self, monkeypatch):
        calls = self._run_with_mock_connect(monkeypatch)
        # NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS enforced
        alter = [c for c in calls if "ALTER ROLE" in c][0]
        for token in ("NOSUPERUSER", "NOCREATEDB", "NOCREATEROLE", "NOINHERIT", "NOBYPASSRLS"):
            assert token in alter, f"ALTER ROLE missing {token}: {alter}"
