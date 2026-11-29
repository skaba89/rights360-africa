"""Unit tests for app.invitations — Pydantic model validation (no DB).

Covers the customer-invitation models that gate the platform-admin invite +
accept endpoints: email format/length and token/password constraints.
"""
import pytest
from pydantic import ValidationError, SecretStr

from app.invitations import InvitationCreate, InvitationAccept


class TestInvitationCreate:
    def test_accepts_valid_email(self):
        m = InvitationCreate(email="Admin@Example.COM")
        # the endpoint lower-cases; the model itself preserves case
        assert m.email == "Admin@Example.COM"

    @pytest.mark.parametrize("bad", [
        "",                       # too short + empty
        "ab",                     # min_length=3
        "noatsign.com",           # missing @
        "no-dot@example",         # missing TLD dot
        "spaces @example.com",    # contains spaces
        "a" * 255 + "@x.co",      # max_length=254 exceeded
        "plainwrong",             # no @ no dot
        "@no-local.com",          # empty local part
    ])
    def test_rejects_invalid_email(self, bad):
        with pytest.raises(ValidationError):
            InvitationCreate(email=bad)

    def test_email_max_length_boundary(self):
        # exactly 254 chars is the RFC 5321 max; build one valid address of that length
        local = "a" * (254 - len("@x.co"))
        m = InvitationCreate(email=f"{local}@x.co")
        assert len(m.email) == 254


class TestInvitationAccept:
    def test_accepts_valid_token_and_password(self):
        token = "a" * 64
        m = InvitationAccept(token=SecretStr(token), password=SecretStr("a-secure-password-12"))
        assert m.token.get_secret_value() == token

    def test_token_must_be_exactly_64_chars(self):
        with pytest.raises(ValidationError):
            InvitationAccept(token=SecretStr("a" * 63), password=SecretStr("a-secure-password-12"))
        with pytest.raises(ValidationError):
            InvitationAccept(token=SecretStr("a" * 65), password=SecretStr("a-secure-password-12"))

    def test_password_min_length_12(self):
        with pytest.raises(ValidationError):
            InvitationAccept(token=SecretStr("a" * 64), password=SecretStr("short-pass"))  # 9 chars

    def test_password_max_length_256(self):
        with pytest.raises(ValidationError):
            InvitationAccept(token=SecretStr("a" * 64), password=SecretStr("a" * 257))

    def test_password_boundary_12_and_256(self):
        InvitationAccept(token=SecretStr("a" * 64), password=SecretStr("a" * 12))
        InvitationAccept(token=SecretStr("a" * 64), password=SecretStr("a" * 256))
