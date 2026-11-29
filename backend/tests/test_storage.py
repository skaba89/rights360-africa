"""Unit tests for app.storage — Fernet object store + HMAC presign (no DB).

storage.py is a self-contained filesystem+Fernet+HMAC module (no Postgres).
Tests use a tmp STORAGE_DIR + a test secret via monkeypatch on the module
attributes (read at call-time, not import-time, so monkeypatch is safe).

Covers: put/get round-trip (encrypted + raw), delete idempotency, presign/
verify_presign round-trip, expired-token rejection, tampered-signature
rejection, and malformed-token handling.
"""
import time
import pytest

from app import storage as storage_mod


@pytest.fixture
def store(tmp_path, monkeypatch):
    """Point storage at a temp dir + a fixed test secret."""
    monkeypatch.setattr(storage_mod, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(storage_mod, "_STORAGE_SECRET", "test-secret-for-unit-tests")
    return storage_mod


class TestPutGetEncrypted:
    def test_roundtrip_encrypted(self, store):
        data = b"sensitive MFA recovery payload"
        key = store.put("tenantA/secret.bin", data, encrypt=True)
        assert key == "tenantA/secret.bin"
        assert store.get(key, encrypted=True) == data

    def test_roundtrip_raw(self, store):
        data = b"public asset bytes"
        key = store.put("assets/logo.png", data, encrypt=False)
        assert store.get(key, encrypted=False) == data

    def test_encrypted_blob_is_not_plaintext_on_disk(self, store):
        data = b"plaintext-secret"
        key = store.put("secret.dat", data, encrypt=True)
        on_disk = (store.STORAGE_DIR / key).read_bytes()
        # the ciphertext must not contain the plaintext substring
        assert data not in on_disk
        assert on_disk != data

    def test_get_missing_raises(self, store):
        with pytest.raises(FileNotFoundError):
            store.get("does/not/exist", encrypted=False)

    def test_creates_nested_dirs(self, store):
        store.put("a/b/c/d.txt", b"x", encrypt=False)
        assert store.get("a/b/c/d.txt", encrypted=False) == b"x"


class TestDelete:
    def test_delete_removes_object(self, store):
        store.put("to-delete.bin", b"data", encrypt=False)
        store.delete("to-delete.bin")
        with pytest.raises(FileNotFoundError):
            store.get("to-delete.bin", encrypted=False)

    def test_delete_missing_is_idempotent(self, store):
        # deleting a non-existent key must not raise
        store.delete("never-existed")


class TestPresign:
    def test_roundtrip(self, store):
        token = store.presign("docs/contract.pdf")
        assert store.verify_presign(token) == "docs/contract.pdf"

    def test_default_expiry_15_min(self, store):
        token = store.presign("k")
        # decode expiry to verify it's ~now + 900s
        import base64
        payload, _ = base64.urlsafe_b64decode(token.encode()).decode().rsplit("|", 1)
        _, exp = payload.rsplit("|", 1)
        assert 800 <= int(exp) - int(time.time()) <= 920

    def test_custom_expiry(self, store):
        token = store.presign("k", expires_in=60)
        import base64
        payload, _ = base64.urlsafe_b64decode(token.encode()).decode().rsplit("|", 1)
        _, exp = payload.rsplit("|", 1)
        assert 50 <= int(exp) - int(time.time()) <= 70

    def test_expired_token_rejected(self, store):
        token = store.presign("k", expires_in=-10)  # already expired
        with pytest.raises(ValueError, match="expired"):
            store.verify_presign(token)

    def test_tampered_signature_rejected(self, store):
        token = store.presign("k")
        # flip the last char of the signature to corrupt it
        tampered = token[:-1] + ("a" if token[-1] != "a" else "b")
        with pytest.raises(ValueError, match="invalid signature"):
            store.verify_presign(tampered)

    def test_malformed_token_rejected(self, store):
        with pytest.raises(ValueError, match="malformed"):
            store.verify_presign("not-a-valid-token")

    def test_wrong_secret_rejects_token(self, store, monkeypatch):
        token = store.presign("k")
        # rotate the secret after signing -> HMAC no longer matches
        monkeypatch.setattr(storage_mod, "_STORAGE_SECRET", "different-secret")
        with pytest.raises(ValueError, match="invalid signature"):
            store.verify_presign(token)
