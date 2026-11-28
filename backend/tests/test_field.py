"""Unit tests for the PHASE 7 field-mobile module (no database required).

Run by the ``api`` CI job. Covers Pydantic validation (mission, stop, device,
signature, conflict payloads), the storage backend reuse, and auth-gating. The
behavioral flow (missions, devices, attachments, signatures, conflicts,
license_status) is exercised against a real database by
``field_integration.py`` in the ``docker`` job.
"""
import hashlib
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.field_mobile import (MissionData, MissionStatusData, StopData, StopStatusData,
                              DeviceData, SignatureData, ConflictData)
from app import storage


def test_mission_validation():
    from datetime import date
    m = MissionData(agent_id="12345678-1234-1234-1234-123456789012", title="Tournée Abidjan", planned_date=date(2026, 12, 1))
    assert m.title == "Tournée Abidjan"
    with pytest.raises(ValueError):
        MissionData(agent_id="12345678-1234-1234-1234-123456789012", title="")


def test_stop_validation():
    s = StopData(operator_id="12345678-1234-1234-1234-123456789012", sequence=1)
    assert s.notes == ""
    with pytest.raises(ValueError):
        StopData(operator_id="12345678-1234-1234-1234-123456789012", sequence=0)


def test_device_validation():
    d = DeviceData(device_label="Agent phone", platform="android", fingerprint="abc123def456")
    assert d.platform == "android"
    with pytest.raises(ValueError):
        DeviceData(device_label="x", platform="windows", fingerprint="abc")
    with pytest.raises(ValueError):
        DeviceData(device_label="x" * 200, platform="ios", fingerprint="abc")


def test_signature_validation():
    h = hashlib.sha256(b"sig").hexdigest()
    assert SignatureData(signature_hash=h).signature_hash == h
    with pytest.raises(ValueError):
        SignatureData(signature_hash="deadbeef")  # too short
    with pytest.raises(ValueError):
        SignatureData(signature_hash="z" * 64)  # non-hex


def test_conflict_validation():
    c = ConflictData(conflict_kind="diverged", server_payload={"a": 1}, client_payload={"a": 2})
    assert c.conflict_kind == "diverged"
    with pytest.raises(ValueError):
        ConflictData(conflict_kind="unknown", server_payload={}, client_payload={})


def test_status_payloads():
    assert MissionStatusData(status="active").status == "active"
    with pytest.raises(ValueError):
        MissionStatusData(status="paused")
    assert StopStatusData(status="done").status == "done"
    with pytest.raises(ValueError):
        StopStatusData(status="pending")


def test_storage_reuse_for_attachments(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "STORAGE_DIR", tmp_path)
    data = b"fake-photo-bytes" * 100
    storage.put("field/attach.bin", data, encrypt=False)
    assert storage.get("field/attach.bin", encrypted=False) == data


def test_field_mobile_routes_require_auth():
    for path in ("/api/v1/field/mobile/missions", "/api/v1/field/mobile/devices",
                 "/api/v1/field/mobile/conflicts"):
        assert TestClient(app).get(path).status_code == 401, path
