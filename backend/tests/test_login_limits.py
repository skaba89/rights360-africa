"""Unit tests for app.login_limits — bucket_key + reserve_login (no DB).

Deepens the original smoke test (bucket_key separation) with edge cases for
``bucket_key`` + a full mock-based coverage of ``reserve_login`` (the login
rate-limit gate). ``reserve_login`` is exercised with ``get_engine`` mocked so
the 429 logic + headers + SQL are verified without a database. Pure (no DB) —
runs in the api job.
"""
import pytest
from fastapi import HTTPException

from app.login_limits import bucket_key, reserve_login
from app import login_limits as llmod


# ---------------------------------------------------------------------------
# bucket_key — pure key derivation (sha256)
# ---------------------------------------------------------------------------

class TestBucketKey:
    def test_separation_by_kind(self):
        assert bucket_key("peer", "example") != bucket_key("account", "example")

    def test_same_kind_value_is_deterministic(self):
        assert bucket_key("account", "example") == bucket_key("account", "example")

    def test_length_bounded(self):
        assert len(bucket_key("account", "example")) <= 80

    def test_no_plaintext_value(self):
        assert "example" not in bucket_key("account", "example")

    def test_kind_prefix_present(self):
        # the kind is the literal prefix (not hashed) so the bucket namespace
        # is readable in the login_buckets table
        assert bucket_key("peer", "x").startswith("peer:")
        assert bucket_key("account", "x").startswith("account:")

    def test_empty_value(self):
        # sha256 of empty string is still a valid hash; no crash
        k = bucket_key("account", "")
        assert k.startswith("account:")
        assert len(k) <= 80

    def test_unicode_value(self):
        k = bucket_key("account", "utilisateur@exémple.com")
        assert k.startswith("account:")
        assert "utilisateur" not in k  # no plaintext

    def test_long_value(self):
        k = bucket_key("account", "x" * 10000)
        assert len(k) <= 80  # hash collapses any input to a fixed length

    def test_different_values_differ(self):
        assert bucket_key("account", "alice") != bucket_key("account", "bob")

    def test_different_kinds_differ_for_same_value(self):
        assert bucket_key("peer", "1.2.3.4") != bucket_key("account", "1.2.3.4")


# ---------------------------------------------------------------------------
# reserve_login — mocked get_engine (no DB)
# ---------------------------------------------------------------------------

class _Result:
    def __init__(self, scalar):
        self._s = scalar

    def scalar_one(self):
        return self._s


class _FakeConn:
    def __init__(self, counts):
        self._counts = list(counts)
        self._i = 0
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, stmt, params=None):
        self.calls.append((str(stmt), params))
        c = self._counts[self._i] if self._i < len(self._counts) else 0
        self._i += 1
        return _Result(c)


class _FakeEngine:
    def __init__(self, conn):
        self._conn = conn

    def begin(self):
        return self._conn


@pytest.fixture
def mock_engine(monkeypatch):
    holder = {}

    def set_counts(counts):
        conn = _FakeConn(counts)
        holder["conn"] = conn
        return conn

    monkeypatch.setattr(
        llmod, "get_engine",
        lambda: _FakeEngine(holder.get("conn", _FakeConn([]))),
    )
    return set_counts


class TestReserveLoginUnderLimit:
    def test_both_under_limit_no_raise(self, mock_engine):
        # peer bucket limit 100, account bucket limit 10
        conn = mock_engine([50, 5])
        reserve_login("user@example.com", "org-uuid", "1.2.3.4")  # no raise
        assert len(conn.calls) == 2  # one INSERT per bucket

    def test_exactly_at_limit_no_raise(self, mock_engine):
        # count == limit is allowed (the gate is count > limit)
        mock_engine([100, 10])
        reserve_login("user@example.com", "org-uuid", "1.2.3.4")  # no raise


class TestReserveLoginBlocked:
    def test_account_over_limit_raises_429(self, mock_engine):
        # account bucket count 11 > limit 10
        mock_engine([50, 11])
        with pytest.raises(HTTPException) as exc:
            reserve_login("user@example.com", "org-uuid", "1.2.3.4")
        assert exc.value.status_code == 429

    def test_peer_over_limit_raises_429(self, mock_engine):
        # peer bucket count 101 > limit 100
        mock_engine([101, 5])
        with pytest.raises(HTTPException) as exc:
            reserve_login("user@example.com", "org-uuid", "1.2.3.4")
        assert exc.value.status_code == 429

    def test_both_over_limit_raises_429(self, mock_engine):
        mock_engine([101, 11])
        with pytest.raises(HTTPException) as exc:
            reserve_login("user@example.com", "org-uuid", "1.2.3.4")
        assert exc.value.status_code == 429

    def test_429_has_retry_after_header(self, mock_engine):
        mock_engine([50, 11])
        with pytest.raises(HTTPException) as exc:
            reserve_login("user@example.com", "org-uuid", "1.2.3.4")
        assert exc.value.headers["Retry-After"] == "60"

    def test_429_has_no_store_cache_control(self, mock_engine):
        mock_engine([50, 11])
        with pytest.raises(HTTPException) as exc:
            reserve_login("user@example.com", "org-uuid", "1.2.3.4")
        assert exc.value.headers["Cache-Control"] == "no-store"


class TestReserveLoginSql:
    def test_issues_login_buckets_upsert(self, mock_engine):
        conn = mock_engine([50, 5])
        reserve_login("user@example.com", "org-uuid", "1.2.3.4")
        for stmt, _ in conn.calls:
            assert "login_buckets" in stmt
            assert "ON CONFLICT" in stmt
            assert "RETURNING attempts" in stmt

    def test_two_buckets_one_per_kind(self, mock_engine):
        conn = mock_engine([50, 5])
        reserve_login("user@example.com", "org-uuid", "1.2.3.4")
        # first call = peer bucket, second = account bucket
        assert len(conn.calls) == 2
        peer_key = conn.calls[0][1]["key"]
        acct_key = conn.calls[1][1]["key"]
        assert peer_key.startswith("peer:")
        assert acct_key.startswith("account:")
        assert peer_key != acct_key

    def test_email_normalized_in_account_bucket(self, mock_engine):
        # the account bucket key is derived from email.strip().lower()
        conn = mock_engine([50, 5])
        reserve_login("  User@Example.COM  ", "org-uuid", "1.2.3.4")
        acct_key = conn.calls[1][1]["key"]
        expected = bucket_key("account", "user@example.com")
        assert acct_key == expected

    def test_peer_value_used_raw_in_peer_bucket(self, mock_engine):
        conn = mock_engine([50, 5])
        reserve_login("user@example.com", "org-uuid", "1.2.3.4")
        peer_key = conn.calls[0][1]["key"]
        expected = bucket_key("peer", "1.2.3.4")
        assert peer_key == expected
