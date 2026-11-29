"""Unit tests for app.tenant — tenant_transaction contextmanager.

tenant_transaction is the internal RLS boundary setter: it normalizes the
organization UUID, sets the 'app.tenant_id' Postgres setting for the
transaction, and yields the connection. The UUID validation is pure logic
(no DB) and is tested directly; the set_config call is verified with a
mocked engine so no real Postgres is required.
"""
from uuid import UUID, uuid4
import pytest

from app import tenant as tenant_mod


class TestTenantTransactionUUIDValidation:
    def test_invalid_uuid_raises_before_db(self):
        # UUID(str(...)) raises ValueError before get_engine() is ever called
        with pytest.raises(ValueError):
            with tenant_mod.tenant_transaction("not-a-uuid"):
                pass  # pragma: no cover - never reached

    @pytest.mark.parametrize("bad", ["", "12345", "zzzzzzzz-zzzz-zzzz-zzzz-zzzzzzzzzzzz", "abc-def"])
    def test_rejects_malformed_uuids(self, bad):
        with pytest.raises(ValueError):
            with tenant_mod.tenant_transaction(bad):
                pass  # pragma: no cover

    def test_accepts_uuid_object(self):
        # a real UUID object must round-trip without raising
        uid = uuid4()
        # We only validate that entering does not raise on UUID parsing;
        # get_engine is mocked below for the full path.
        import unittest.mock as mck
        fake_conn = mck.MagicMock()
        fake_begin = mck.MagicMock()
        fake_begin.__enter__.return_value = fake_conn
        fake_begin.__exit__.return_value = False
        fake_engine = mck.MagicMock()
        fake_engine.begin.return_value = fake_begin
        with mck.patch.object(tenant_mod, "get_engine", return_value=fake_engine):
            with tenant_mod.tenant_transaction(uid) as conn:
                assert conn is fake_conn


class TestTenantTransactionSetConfig:
    def test_sets_normalized_uuid_string(self):
        import unittest.mock as mck
        uid = uuid4()
        fake_conn = mck.MagicMock()
        fake_begin = mck.MagicMock()
        fake_begin.__enter__.return_value = fake_conn
        fake_begin.__exit__.return_value = False
        fake_engine = mck.MagicMock()
        fake_engine.begin.return_value = fake_begin
        with mck.patch.object(tenant_mod, "get_engine", return_value=fake_engine):
            with tenant_mod.tenant_transaction(uid):
                pass
        # set_config('app.tenant_id', <normalized uuid str>, true) must be called once
        assert fake_conn.execute.call_count == 1
        args, _ = fake_conn.execute.call_args
        # the second positional arg is the params dict with 'tenant' = str(uid)
        params = args[1]
        assert params["tenant"] == str(uid)
