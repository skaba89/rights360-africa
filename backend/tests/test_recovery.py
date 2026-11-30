"""Unit tests for app.recovery — normalize, code_hash, consume_recovery, generate_codes.

Deepens the original 11-line smoke test (normalize + code_hash basic + invalid
codes skip DB) with full coverage of the pure format-validation surface + a
mock-based coverage of generate_codes + consume_recovery's DB path. Pure (no
DB — conn is mocked) — runs in the api job.
"""
import re
import pytest

from app.recovery import code_hash, normalize, consume_recovery, generate_codes


# ---------------------------------------------------------------------------
# normalize + code_hash — pure
# ---------------------------------------------------------------------------

class TestNormalize:
    def test_strips_dashes_and_uppercases(self):
        assert normalize("01234567-89abcdef-01234567-89abcdef") == "0123456789ABCDEF0123456789ABCDEF"

    def test_already_normalized_unchanged(self):
        assert normalize("0123456789ABCDEF") == "0123456789ABCDEF"

    def test_all_dashes_becomes_empty(self):
        assert normalize("--------") == ""

    def test_empty_string(self):
        assert normalize("") == ""

    def test_lowercase_uppercased(self):
        assert normalize("abcdef") == "ABCDEF"

    def test_mixed_case_uppercased(self):
        assert normalize("aBcDeF") == "ABCDEF"

    def test_only_first_segment(self):
        assert normalize("01234567") == "01234567"


class TestCodeHash:
    def test_is_64_hex_chars(self):
        assert len(code_hash("0123456789abcdef")) == 64
        assert re.fullmatch(r"[0-9a-f]{64}", code_hash("0123456789abcdef"))

    def test_deterministic(self):
        assert code_hash("0123456789abcdef") == code_hash("0123456789abcdef")

    def test_normalizes_before_hashing(self):
        # the dashed form and the normalized form hash to the same value
        assert code_hash("01234567-89abcdef") == code_hash("0123456789ABCDEF")

    def test_different_codes_differ(self):
        assert code_hash("0123456789abcdef") != code_hash("fedcba9876543210")

    def test_not_plaintext(self):
        code = "0123456789abcdef"
        assert code_hash(code) != code

    def test_empty_string_hashed(self):
        # sha256 of empty string is a valid 64-char hash (normalize("")=="")
        assert len(code_hash("")) == 64


# ---------------------------------------------------------------------------
# consume_recovery — format validation (no DB) + DB path (mocked)
# ---------------------------------------------------------------------------

class _ExplodingConn:
    """A conn whose .execute raises — used to prove invalid formats skip the DB."""
    def execute(self, stmt, params=None):
        raise AssertionError("DB should not be queried for an invalid format")


class TestConsumeRecoveryInvalidFormat:
    @pytest.mark.parametrize("code", [
        None, "", "wrong", "é" * 32,
        "abc",                       # too short
        "g" * 32,                    # 32 chars but not hex
        "0" * 33,                    # 33 hex chars (not exactly 32)
        "01234567-89abcdef-01234567",  # 3 segments, not 4
        "01234567-89abcdef-01234567-89abcdef-extra",  # 5 segments
    ])
    def test_invalid_format_returns_false_without_db(self, code):
        # _ExplodingConn.execute raises if called; consume_recovery must return
        # False BEFORE touching the DB for any invalid format
        assert consume_recovery(_ExplodingConn(), "acct", code) is False


class _ScalarResult:
    def __init__(self, val):
        self._v = val

    def scalar_one_or_none(self):
        return self._v


class _FakeConn:
    def __init__(self, scalar):
        self._scalar = scalar
        self.calls = []

    def execute(self, stmt, params=None):
        self.calls.append((str(stmt), params))
        return _ScalarResult(self._scalar)


class TestConsumeRecoveryValidFormat:
    def test_valid_dashed_format_proceeds_to_db_and_matches(self):
        conn = _FakeConn(scalar="acct-uuid")  # DB finds the code
        assert consume_recovery(conn, "acct-uuid", "01234567-89abcdef-01234567-89abcdef") is True
        assert len(conn.calls) == 1
        assert "DELETE FROM mfa_recovery_codes" in conn.calls[0][0]
        assert "RETURNING account_id" in conn.calls[0][0]

    def test_valid_dashed_format_proceeds_to_db_and_misses(self):
        conn = _FakeConn(scalar=None)  # DB does not find the code
        assert consume_recovery(conn, "acct-uuid", "01234567-89abcdef-01234567-89abcdef") is False

    def test_valid_compact_lowercase_format_proceeds_to_db(self):
        # 32 lowercase hex chars (no dashes) is accepted by the regex
        conn = _FakeConn(scalar="acct-uuid")
        code = "0123456789abcdef" * 2
        assert consume_recovery(conn, "acct-uuid", code) is True
        assert len(conn.calls) == 1

    def test_hash_param_is_normalized(self):
        # the params sent to DB use code_hash(normalize(code))
        conn = _FakeConn(scalar="acct-uuid")
        code = "01234567-89abcdef-01234567-89abcdef"
        consume_recovery(conn, "acct-uuid", code)
        params = conn.calls[0][1]
        assert params["hash"] == code_hash(code)
        assert params["id"] == "acct-uuid"


# ---------------------------------------------------------------------------
# generate_codes — mocked conn
# ---------------------------------------------------------------------------

class _GenConn:
    def __init__(self):
        self.calls = []

    def execute(self, stmt, params=None):
        self.calls.append((str(stmt), params))
        return None  # generate_codes ignores the return value


class TestGenerateCodes:
    def test_returns_ten_codes(self):
        codes = generate_codes(_GenConn(), "acct-uuid")
        assert isinstance(codes, list)
        assert len(codes) == 10

    def test_each_code_is_dashed_hex_8_8_8_8(self):
        codes = generate_codes(_GenConn(), "acct-uuid")
        pat = re.compile(r"^[0-9A-F]{8}(?:-[0-9A-F]{8}){3}$")
        for c in codes:
            assert pat.fullmatch(c), f"bad format: {c}"

    def test_codes_are_unique(self):
        codes = generate_codes(_GenConn(), "acct-uuid")
        assert len(set(codes)) == 10

    def test_issues_delete_then_insert(self):
        conn = _GenConn()
        generate_codes(conn, "acct-uuid")
        assert len(conn.calls) == 2
        assert "DELETE FROM mfa_recovery_codes" in conn.calls[0][0]
        assert "INSERT INTO mfa_recovery_codes" in conn.calls[1][0]

    def test_insert_uses_hashed_codes(self):
        conn = _GenConn()
        codes = generate_codes(conn, "acct-uuid")
        insert_params = conn.calls[1][1]  # list of {id, hash} dicts
        assert isinstance(insert_params, list)
        assert len(insert_params) == 10
        for entry, raw in zip(insert_params, codes):
            assert entry["id"] == "acct-uuid"
            assert entry["hash"] == code_hash(raw)

    def test_delete_uses_account_id(self):
        conn = _GenConn()
        generate_codes(conn, "acct-uuid")
        delete_params = conn.calls[0][1]
        assert delete_params == {"id": "acct-uuid"}
