"""Unit tests for app.mfa — TOTP matching + secret/cipher helpers (no DB).

Deepens the original smoke test (matching_step valid + a couple of invalid
cases) with edge-case coverage of matching_step + new_secret + a cipher
round-trip test (encrypt → decrypt) using a test Fernet key. Pure (no DB) —
runs in the api job.

consume_code is DB + cipher dependent and is covered by the docker
integration checks; this file focuses on the pure crypto/parse surface.
"""
import os
import pyotp
import pytest
from cryptography.fernet import Fernet

from app.mfa import matching_step, new_secret, cipher


class TestMatchingStep:
    def test_valid_totp_at_now(self):
        secret = pyotp.random_base32()
        now = 1800000000
        totp = pyotp.TOTP(secret)
        assert matching_step(secret, totp.at(now), now) == now // 30

    def test_valid_totp_at_previous_window(self):
        secret = pyotp.random_base32()
        now = 1800000000
        totp = pyotp.TOTP(secret)
        assert matching_step(secret, totp.at(now - 30), now) == now // 30 - 1

    def test_valid_totp_at_next_window(self):
        # the ±1 window is accepted (drift tolerance)
        secret = pyotp.random_base32()
        now = 1800000000
        totp = pyotp.TOTP(secret)
        assert matching_step(secret, totp.at(now + 30), now) == now // 30 + 1

    def test_invalid_alpha_code(self):
        secret = pyotp.random_base32()
        assert matching_step(secret, "abcdef", 1800000000) is None

    def test_invalid_too_long_code(self):
        secret = pyotp.random_base32()
        assert matching_step(secret, "1234567", 1800000000) is None

    def test_invalid_too_short_code(self):
        secret = pyotp.random_base32()
        assert matching_step(secret, "12345", 1800000000) is None

    def test_empty_code(self):
        secret = pyotp.random_base32()
        assert matching_step(secret, "", 1800000000) is None

    def test_non_ascii_code(self):
        secret = pyotp.random_base32()
        # 6 chars but not ascii digits
        assert matching_step(secret, "12é456", 1800000000) is None

    def test_code_with_spaces(self):
        secret = pyotp.random_base32()
        assert matching_step(secret, "123 56", 1800000000) is None

    def test_wrong_code_valid_format(self):
        # 6 ascii digits that do not match the secret -> None
        secret = pyotp.random_base32()
        assert matching_step(secret, "000000", 1800000000) is None

    def test_non_digit_six_chars(self):
        secret = pyotp.random_base32()
        assert matching_step(secret, "------", 1800000000) is None

    def test_window_boundary_step_zero(self):
        # candidate step-1 must be >= 0 to be tried; at step 0, step-1 is -1
        # (skipped). A valid code for step 0 still matches.
        secret = pyotp.random_base32()
        # now chosen so step == 0
        now = 15
        totp = pyotp.TOTP(secret)
        assert matching_step(secret, totp.at(0), now) == 0


class TestNewSecret:
    def test_returns_non_empty_string(self):
        s = new_secret()
        assert isinstance(s, str)
        assert len(s) > 0

    def test_default_length_is_32(self):
        # pyotp.random_base32() default length is 32
        s = new_secret()
        assert len(s) == 32

    def test_is_valid_base32(self):
        # base32 alphabet: A-Z and 2-7
        s = new_secret()
        assert all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567" for c in s)

    def test_two_calls_differ(self):
        # extremely unlikely to collide for a CSPRNG
        assert new_secret() != new_secret()

    def test_generated_secret_produces_valid_totp(self):
        s = new_secret()
        totp = pyotp.TOTP(s)
        code = totp.at(1800000000)
        assert matching_step(s, code, 1800000000) is not None


class TestCipher:
    def test_round_trip_encrypt_decrypt(self, monkeypatch):
        key = Fernet.generate_key().decode()
        monkeypatch.setenv("MFA_ENCRYPTION_KEY", key)
        tok = "secret-mfa-token-for-test"
        enc = cipher().encrypt(tok.encode())
        dec = cipher().decrypt(enc).decode()
        assert dec == tok

    def test_ciphertext_differs_from_plaintext(self, monkeypatch):
        key = Fernet.generate_key().decode()
        monkeypatch.setenv("MFA_ENCRYPTION_KEY", key)
        tok = "secret-mfa-token-for-test"
        enc = cipher().encrypt(tok.encode())
        assert enc != tok.encode()

    def test_two_encryptions_of_same_token_differ(self, monkeypatch):
        # Fernet includes a random IV, so two encryptions of the same plaintext
        # produce different ciphertexts
        key = Fernet.generate_key().decode()
        monkeypatch.setenv("MFA_ENCRYPTION_KEY", key)
        tok = "secret-mfa-token-for-test"
        enc1 = cipher().encrypt(tok.encode())
        enc2 = cipher().encrypt(tok.encode())
        assert enc1 != enc2
