"""Unit tests for app.bootstrap_platform_admin — argparse + grant/revoke flow (no DB).

Covers the argparse validation (action choices, UUID typing, required args) via
mocked ``sys.argv`` + the full grant/revoke flow with ``get_engine`` mocked
(eligibility check, INSERT/UPDATE, session deletion, rowcount guard). Pure
(no DB) — runs in the api job.
"""
import sys
import uuid

import pytest

from app import bootstrap_platform_admin as bpa


class _Result:
    """Fake execute() result: configurable scalar_one_or_none + rowcount."""
    def __init__(self, scalar=None, rowcount=0):
        self._scalar = scalar
        self.rowcount = rowcount

    def scalar_one_or_none(self):
        return self._scalar


class _FakeConn:
    def __init__(self, results):
        self._results = list(results)
        self._idx = 0
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, stmt, params=None):
        self.calls.append(str(stmt))
        if self._idx < len(self._results):
            r = self._results[self._idx]
            self._idx += 1
            return r
        return _Result()


class _FakeEngine:
    def __init__(self, conn):
        self._conn = conn

    def begin(self):
        return self._conn


@pytest.fixture
def mock_engine(monkeypatch):
    """Mock get_engine; returns (set_results) so each test configures the conn."""
    holder = {}

    def set_results(results):
        conn = _FakeConn(results)
        holder["conn"] = conn
        return conn

    monkeypatch.setattr(
        bpa, "get_engine",
        lambda migration=True: _FakeEngine(holder.get("conn", _FakeConn([]))),
    )
    return set_results


def _ids():
    return str(uuid.uuid4()), str(uuid.uuid4())


class TestArgparseValidation:
    def test_rejects_invalid_action(self, mock_engine, monkeypatch):
        aid, oid = _ids()
        monkeypatch.setattr(sys, "argv",
                            ["prog", "invalid", "--account-id", aid, "--organization-id", oid])
        with pytest.raises(SystemExit):
            bpa.main()

    def test_rejects_non_uuid_account_id(self, mock_engine, monkeypatch):
        oid = str(uuid.uuid4())
        monkeypatch.setattr(sys, "argv",
                            ["prog", "grant", "--account-id", "not-a-uuid", "--organization-id", oid])
        with pytest.raises(SystemExit):
            bpa.main()

    def test_rejects_non_uuid_org_id(self, mock_engine, monkeypatch):
        aid = str(uuid.uuid4())
        monkeypatch.setattr(sys, "argv",
                            ["prog", "revoke", "--account-id", aid, "--organization-id", "also-not-uuid"])
        with pytest.raises(SystemExit):
            bpa.main()

    def test_rejects_missing_action(self, mock_engine, monkeypatch):
        aid, oid = _ids()
        monkeypatch.setattr(sys, "argv",
                            ["prog", "--account-id", aid, "--organization-id", oid])
        with pytest.raises(SystemExit):
            bpa.main()

    def test_rejects_missing_account_id(self, mock_engine, monkeypatch):
        oid = str(uuid.uuid4())
        monkeypatch.setattr(sys, "argv",
                            ["prog", "grant", "--organization-id", oid])
        with pytest.raises(SystemExit):
            bpa.main()

    def test_accepts_valid_grant_args(self, mock_engine, monkeypatch):
        aid, oid = _ids()
        monkeypatch.setattr(sys, "argv",
                            ["prog", "grant", "--account-id", aid, "--organization-id", oid])
        mock_engine([_Result(scalar=1), _Result(), _Result()])
        bpa.main()  # no SystemExit

    def test_accepts_valid_revoke_args(self, mock_engine, monkeypatch):
        aid, oid = _ids()
        monkeypatch.setattr(sys, "argv",
                            ["prog", "revoke", "--account-id", aid, "--organization-id", oid])
        mock_engine([_Result(rowcount=1), _Result()])
        bpa.main()  # no SystemExit


class TestGrantFlow:
    def test_eligible_inserts_admin(self, mock_engine, monkeypatch):
        aid, oid = _ids()
        monkeypatch.setattr(sys, "argv",
                            ["prog", "grant", "--account-id", aid, "--organization-id", oid])
        conn = mock_engine([_Result(scalar=1), _Result(), _Result()])
        bpa.main()
        joined = "\n".join(conn.calls)
        assert "INSERT INTO platform_admins" in joined
        assert "ON CONFLICT(account_id)" in joined

    def test_not_eligible_raises(self, mock_engine, monkeypatch):
        aid, oid = _ids()
        monkeypatch.setattr(sys, "argv",
                            ["prog", "grant", "--account-id", aid, "--organization-id", oid])
        conn = mock_engine([_Result(scalar=None)])
        with pytest.raises(SystemExit, match="MFA"):
            bpa.main()
        # only the eligibility SELECT ran, no INSERT
        assert len(conn.calls) == 1
        assert "memberships" in conn.calls[0]

    def test_eligibility_checks_admin_role_and_mfa(self, mock_engine, monkeypatch):
        aid, oid = _ids()
        monkeypatch.setattr(sys, "argv",
                            ["prog", "grant", "--account-id", aid, "--organization-id", oid])
        conn = mock_engine([_Result(scalar=1), _Result(), _Result()])
        bpa.main()
        elig = conn.calls[0]
        assert "m.role='admin'" in elig
        assert "m.active" in elig
        assert "f.enabled" in elig  # account_mfa enabled


class TestRevokeFlow:
    def test_found_sets_inactive(self, mock_engine, monkeypatch):
        aid, oid = _ids()
        monkeypatch.setattr(sys, "argv",
                            ["prog", "revoke", "--account-id", aid, "--organization-id", oid])
        conn = mock_engine([_Result(rowcount=1), _Result()])
        bpa.main()
        joined = "\n".join(conn.calls)
        assert "UPDATE platform_admins SET active=false" in joined

    def test_not_found_raises(self, mock_engine, monkeypatch):
        aid, oid = _ids()
        monkeypatch.setattr(sys, "argv",
                            ["prog", "revoke", "--account-id", aid, "--organization-id", oid])
        conn = mock_engine([_Result(rowcount=0)])
        with pytest.raises(SystemExit, match="not found"):
            bpa.main()
        # only the UPDATE ran, no DELETE
        assert len(conn.calls) == 1

    def test_rowcount_two_also_raises(self, mock_engine, monkeypatch):
        # rowcount != 1 (e.g. 2 grants for same account+org) -> ambiguous -> raise
        aid, oid = _ids()
        monkeypatch.setattr(sys, "argv",
                            ["prog", "revoke", "--account-id", aid, "--organization-id", oid])
        mock_engine([_Result(rowcount=2)])
        with pytest.raises(SystemExit, match="not found"):
            bpa.main()


class TestSessionInvalidation:
    def test_grant_deletes_sessions(self, mock_engine, monkeypatch):
        aid, oid = _ids()
        monkeypatch.setattr(sys, "argv",
                            ["prog", "grant", "--account-id", aid, "--organization-id", oid])
        conn = mock_engine([_Result(scalar=1), _Result(), _Result()])
        bpa.main()
        joined = "\n".join(conn.calls)
        assert "DELETE FROM auth_sessions WHERE account_id=:account" in joined

    def test_revoke_deletes_sessions(self, mock_engine, monkeypatch):
        aid, oid = _ids()
        monkeypatch.setattr(sys, "argv",
                            ["prog", "revoke", "--account-id", aid, "--organization-id", oid])
        conn = mock_engine([_Result(rowcount=1), _Result()])
        bpa.main()
        joined = "\n".join(conn.calls)
        assert "DELETE FROM auth_sessions WHERE account_id=:account" in joined
