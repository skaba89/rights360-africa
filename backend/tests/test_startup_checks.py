"""Unit tests for app.startup_checks — MFA encryption key validation (no DB).

Covers ``validate_mfa_encryption_key`` and ``validate_runtime``: the fail-fast
checks that gate application startup. Pure (no DB, no FastAPI lifespan) — runs
in the api job. Uses monkeypatch to control the MFA_ENCRYPTION_KEY env var.
"""
import pytest
from cryptography.fernet import Fernet

from app.startup_checks import validate_mfa_encryption_key, validate_runtime


class TestValidateMfaEncryptionKeyMissing:
    def test_raises_systemexit_when_missing(self, monkeypatch):
        monkeypatch.delenv("MFA_ENCRYPTION_KEY", raising=False)
        with pytest.raises(SystemExit) as exc:
            validate_mfa_encryption_key()
        assert "MFA_ENCRYPTION_KEY" in str(exc.value)

    def test_message_mentions_generation(self, monkeypatch):
        monkeypatch.delenv("MFA_ENCRYPTION_KEY", raising=False)
        with pytest.raises(SystemExit) as exc:
            validate_mfa_encryption_key()
        msg = str(exc.value)
        # helpful message must tell the operator how to generate a key
        assert "Fernet" in msg or "generate" in msg.lower()


class TestValidateMfaEncryptionKeyInvalid:
    def test_raises_systemexit_for_plain_string(self, monkeypatch):
        monkeypatch.setenv("MFA_ENCRYPTION_KEY", "not-a-fernet-key")
        with pytest.raises(SystemExit) as exc:
            validate_mfa_encryption_key()
        assert "Fernet" in str(exc.value) or "valid" in str(exc.value).lower()

    def test_raises_systemexit_for_empty(self, monkeypatch):
        monkeypatch.setenv("MFA_ENCRYPTION_KEY", "")
        with pytest.raises(SystemExit):
            validate_mfa_encryption_key()

    def test_raises_systemexit_for_wrong_length(self, monkeypatch):
        # a Fernet key is 32 url-safe base64 bytes (44 chars); wrong length fails
        monkeypatch.setenv("MFA_ENCRYPTION_KEY", "short")
        with pytest.raises(SystemExit):
            validate_mfa_encryption_key()


class TestValidateMfaEncryptionKeyValid:
    def test_accepts_generated_key(self, monkeypatch):
        key = Fernet.generate_key().decode()
        monkeypatch.setenv("MFA_ENCRYPTION_KEY", key)
        # no exception
        validate_mfa_encryption_key()

    def test_accepts_second_key(self, monkeypatch):
        key = Fernet.generate_key().decode()
        monkeypatch.setenv("MFA_ENCRYPTION_KEY", key)
        validate_mfa_encryption_key()


class TestValidateRuntime:
    def test_delegates_missing_key(self, monkeypatch):
        monkeypatch.delenv("MFA_ENCRYPTION_KEY", raising=False)
        with pytest.raises(SystemExit):
            validate_runtime()

    def test_succeeds_with_valid_key(self, monkeypatch):
        monkeypatch.setenv("MFA_ENCRYPTION_KEY", Fernet.generate_key().decode())
        validate_runtime()

    def test_fails_with_invalid_key(self, monkeypatch):
        monkeypatch.setenv("MFA_ENCRYPTION_KEY", "garbage")
        with pytest.raises(SystemExit):
            validate_runtime()
