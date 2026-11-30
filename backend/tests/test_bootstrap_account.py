"""Unit tests for app.bootstrap_account — extracted validation helpers (no DB).

Covers the pure validation helpers extracted from ``main()``: ``_validate_email``
(normalize + gate), ``_validate_password_length`` (12-256 boundary), and
``_validate_password_match`` (confirmation equality). The DB insert path + the
interactive ``getpass`` prompts are left to manual / integration qualification.
Pure (no DB, no getpass) — runs in the api job.
"""
import pytest

from app.bootstrap_account import (
    _validate_email,
    _validate_password_length,
    _validate_password_match,
)


class TestValidateEmail:
    def test_valid_returns_cleaned(self):
        assert _validate_email("Admin@Example.COM") == "admin@example.com"

    def test_strips_whitespace(self):
        assert _validate_email("  admin@example.com  ") == "admin@example.com"

    def test_lowercases(self):
        assert _validate_email("ADMIN@EXAMPLE.com") == "admin@example.com"

    def test_rejects_empty(self):
        with pytest.raises(ValueError, match="Invalid email"):
            _validate_email("")

    def test_rejects_whitespace_only(self):
        with pytest.raises(ValueError, match="Invalid email"):
            _validate_email("   ")

    def test_rejects_missing_at(self):
        with pytest.raises(ValueError, match="Invalid email"):
            _validate_email("notanemail")

    def test_rejects_too_long(self):
        local = "a" * 250
        with pytest.raises(ValueError, match="Invalid email"):
            _validate_email(f"{local}@x.com")

    def test_accepts_exactly_254(self):
        # 254 is the RFC 5321 max; build an email of exactly that length
        local = "a" * (254 - len("@x.com"))
        email = f"{local}@x.com"
        assert len(email) == 254
        assert _validate_email(email) == email.lower()


class TestValidatePasswordLength:
    def test_rejects_empty(self):
        with pytest.raises(ValueError, match="Password"):
            _validate_password_length("")

    def test_rejects_too_short(self):
        with pytest.raises(ValueError, match="Password"):
            _validate_password_length("x" * 11)

    def test_accepts_min_boundary(self):
        _validate_password_length("x" * 12)  # no raise

    def test_accepts_max_boundary(self):
        _validate_password_length("x" * 256)  # no raise

    def test_rejects_too_long(self):
        with pytest.raises(ValueError, match="Password"):
            _validate_password_length("x" * 257)

    def test_rejects_just_below_min(self):
        with pytest.raises(ValueError, match="Password"):
            _validate_password_length("x" * 11)

    def test_rejects_just_above_max(self):
        with pytest.raises(ValueError, match="Password"):
            _validate_password_length("x" * 257)


class TestValidatePasswordMatch:
    def test_matching_does_not_raise(self):
        _validate_password_match("same-password-123", "same-password-123")

    def test_mismatch_raises(self):
        with pytest.raises(ValueError, match="Password"):
            _validate_password_match("password-one-123", "password-two-456")

    def test_empty_confirm_raises(self):
        with pytest.raises(ValueError, match="Password"):
            _validate_password_match("valid-password-12", "")

    def test_empty_both_raises(self):
        # both empty -> they match, so this does NOT raise (length check is
        # a separate helper). Verify the match helper alone does not raise.
        _validate_password_match("", "")

    def test_case_sensitive(self):
        with pytest.raises(ValueError, match="Password"):
            _validate_password_match("Password-12345", "password-12345")
