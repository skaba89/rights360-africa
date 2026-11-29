"""Unit tests for app.field_mobile — Pydantic model validation (no DB).

Covers the field-mobile mission/stop/device models that gate the PWA
inspection endpoints: title + sequence + device_label length validators,
the status enums, and the platform enum.
"""
from uuid import uuid4
from datetime import date
import pytest
from pydantic import ValidationError

from app.field_mobile import (
    MissionData, MissionStatusData, StopData, StopStatusData, DeviceData,
)


class TestMissionData:
    def test_accepts_valid(self):
        m = MissionData(agent_id=uuid4(), title="Inspection radio Q1")
        assert m.planned_date is None  # default

    def test_title_required(self):
        with pytest.raises(ValidationError):
            MissionData(agent_id=uuid4())

    def test_title_rejects_empty(self):
        with pytest.raises(ValidationError):
            MissionData(agent_id=uuid4(), title="")

    def test_title_rejects_over_200(self):
        with pytest.raises(ValidationError):
            MissionData(agent_id=uuid4(), title="a" * 201)

    def test_title_accepts_exactly_200(self):
        m = MissionData(agent_id=uuid4(), title="a" * 200)
        assert len(m.title) == 200

    def test_planned_date_optional(self):
        m = MissionData(agent_id=uuid4(), title="x", planned_date=date(2026, 12, 1))
        assert m.planned_date == date(2026, 12, 1)

    def test_extra_forbidden(self):
        with pytest.raises(ValidationError):
            MissionData(agent_id=uuid4(), title="x", unexpected=True)

    def test_title_whitespace_stripped(self):
        m = MissionData(agent_id=uuid4(), title="  hello  ")
        assert m.title == "hello"


class TestMissionStatusData:
    @pytest.mark.parametrize("s", ["planned", "active", "completed", "cancelled"])
    def test_accepts_valid(self, s):
        assert MissionStatusData(status=s).status == s

    @pytest.mark.parametrize("bad", ["done", "skipped", "pending", "ACTIVE", "", "draft"])
    def test_rejects_invalid(self, bad):
        with pytest.raises(ValidationError):
            MissionStatusData(status=bad)

    def test_status_required(self):
        with pytest.raises(ValidationError):
            MissionStatusData()

    def test_extra_forbidden(self):
        with pytest.raises(ValidationError):
            MissionStatusData(status="active", note="x")


class TestStopData:
    def test_accepts_valid(self):
        s = StopData(operator_id=uuid4(), sequence=1)
        assert s.notes == ""  # default

    def test_sequence_must_be_positive(self):
        with pytest.raises(ValidationError):
            StopData(operator_id=uuid4(), sequence=0)
        with pytest.raises(ValidationError):
            StopData(operator_id=uuid4(), sequence=-5)

    def test_sequence_accepts_large(self):
        assert StopData(operator_id=uuid4(), sequence=1000).sequence == 1000

    def test_operator_required(self):
        with pytest.raises(ValidationError):
            StopData(sequence=1)

    def test_extra_forbidden(self):
        with pytest.raises(ValidationError):
            StopData(operator_id=uuid4(), sequence=1, foo="bar")


class TestStopStatusData:
    @pytest.mark.parametrize("s", ["done", "skipped"])
    def test_accepts_valid(self, s):
        assert StopStatusData(status=s).status == s

    @pytest.mark.parametrize("bad", ["completed", "active", "DONE", "", "pending"])
    def test_rejects_invalid(self, bad):
        with pytest.raises(ValidationError):
            StopStatusData(status=bad)

    def test_extra_forbidden(self):
        with pytest.raises(ValidationError):
            StopStatusData(status="done", note="x")


class TestDeviceData:
    @pytest.mark.parametrize("p", ["android", "ios", "web"])
    def test_accepts_valid_platform(self, p):
        DeviceData(device_label="Pixel 8", platform=p, fingerprint="abc123")

    @pytest.mark.parametrize("bad", ["windows", "linux", "Android", "", "kaios"])
    def test_rejects_invalid_platform(self, bad):
        with pytest.raises(ValidationError):
            DeviceData(device_label="x", platform=bad, fingerprint="abc")

    def test_device_label_required(self):
        with pytest.raises(ValidationError):
            DeviceData(platform="android", fingerprint="abc")

    def test_device_label_rejects_over_120(self):
        with pytest.raises(ValidationError):
            DeviceData(device_label="a" * 121, platform="android", fingerprint="abc")

    def test_fingerprint_required(self):
        with pytest.raises(ValidationError):
            DeviceData(device_label="x", platform="android")

    def test_extra_forbidden(self):
        with pytest.raises(ValidationError):
            DeviceData(device_label="x", platform="android", fingerprint="abc", extra=1)

    def test_label_whitespace_stripped(self):
        m = DeviceData(device_label="  phone  ", platform="ios", fingerprint="abc")
        assert m.device_label == "phone"
