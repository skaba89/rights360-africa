"""Unit tests for module_access.require_enabled_module (no database required).

Covers the security gate that every feature router depends on: a module is
only accessible when tenant_modules.enabled AND module_entitlements.granted AND
organization active AND entitlement not expired. The conn is mocked so the
test runs in the api job without a DB.
"""
from uuid import uuid4
import pytest
from fastapi import HTTPException
from app.module_access import require_enabled_module


class _FakeResult:
    def __init__(self, value):
        self._v = value
    def scalar_one(self):
        return self._v


class _FakeConn:
    def __init__(self, allowed: bool):
        self._allowed = allowed
        self.last_sql = None
    def execute(self, stmt, params):
        self.last_sql = str(stmt)
        self.last_params = params
        return _FakeResult(self._allowed)


def test_require_enabled_module_allows_when_exists():
    conn = _FakeConn(allowed=True)
    # Should not raise.
    require_enabled_module(conn, "artists")
    assert conn.last_params == {"key": "artists"}


def test_require_enabled_module_raises_403_when_missing():
    conn = _FakeConn(allowed=False)
    with pytest.raises(HTTPException) as exc:
        require_enabled_module(conn, "field_control")
    assert exc.value.status_code == 403
    assert exc.value.detail == "Module unavailable"


def test_require_enabled_module_passes_key_to_query():
    conn = _FakeConn(allowed=True)
    require_enabled_module(conn, "finance")
    assert conn.last_params["key"] == "finance"
