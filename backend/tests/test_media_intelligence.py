"""Unit tests for app.media_intelligence — Pydantic model validation (no DB).

Covers the media-intelligence source/anomaly/forecast models that gate the
media-monitoring endpoints: name/detail/model_version length validators, the
kind + access_type enums, and the forecast_amount/confidence range checks.
"""
from uuid import uuid4
from datetime import date
import pytest
from pydantic import ValidationError

from app.media_intelligence import SourceData, AnomalyData, ForecastData


class TestSourceData:
    def test_accepts_minimal_valid(self):
        s = SourceData(name="RTG Radio", kind="radio")
        assert s.access_type == "official"  # default
        assert s.active is True             # default
        assert s.jurisdiction is None       # default

    @pytest.mark.parametrize("kind", ["radio", "tv", "streaming"])
    def test_accepts_valid_kind(self, kind):
        SourceData(name="x", kind=kind)

    @pytest.mark.parametrize("bad", ["podcast", "print", "RADIO", "", "social"])
    def test_rejects_invalid_kind(self, bad):
        with pytest.raises(ValidationError):
            SourceData(name="x", kind=bad)

    @pytest.mark.parametrize("at", ["official", "scraped", "partner"])
    def test_accepts_valid_access_type(self, at):
        SourceData(name="x", kind="radio", access_type=at)

    @pytest.mark.parametrize("bad", ["free", "paid", "OFFICIAL", "", "unknown"])
    def test_rejects_invalid_access_type(self, bad):
        with pytest.raises(ValidationError):
            SourceData(name="x", kind="radio", access_type=bad)

    def test_name_required(self):
        with pytest.raises(ValidationError):
            SourceData(kind="radio")

    def test_name_rejects_over_120(self):
        with pytest.raises(ValidationError):
            SourceData(name="a" * 121, kind="radio")

    def test_name_accepts_exactly_120(self):
        s = SourceData(name="a" * 120, kind="radio")
        assert len(s.name) == 120

    def test_jurisdiction_optional(self):
        s = SourceData(name="x", kind="tv", jurisdiction="GN")
        assert s.jurisdiction == "GN"

    def test_extra_forbidden(self):
        with pytest.raises(ValidationError):
            SourceData(name="x", kind="radio", extra=1)

    def test_name_whitespace_stripped(self):
        s = SourceData(name="  RTG  ", kind="radio")
        assert s.name == "RTG"


class TestAnomalyData:
    @pytest.mark.parametrize("k", ["duplicate", "anomaly", "missing", "mismatch"])
    def test_accepts_valid_kind(self, k):
        AnomalyData(kind=k)

    @pytest.mark.parametrize("bad", ["error", "warning", "DUPLICATE", "", "other"])
    def test_rejects_invalid_kind(self, bad):
        with pytest.raises(ValidationError):
            AnomalyData(kind=bad)

    def test_kind_required(self):
        with pytest.raises(ValidationError):
            AnomalyData()

    def test_observation_id_optional(self):
        uid = uuid4()
        a = AnomalyData(kind="missing", observation_id=uid)
        assert a.observation_id == uid

    def test_detail_default_empty(self):
        assert AnomalyData(kind="anomaly").detail == ""

    def test_detail_rejects_over_500(self):
        with pytest.raises(ValidationError):
            AnomalyData(kind="anomaly", detail="a" * 501)

    def test_detail_accepts_exactly_500(self):
        a = AnomalyData(kind="anomaly", detail="a" * 500)
        assert len(a.detail) == 500

    def test_extra_forbidden(self):
        with pytest.raises(ValidationError):
            AnomalyData(kind="anomaly", note="x")


class TestForecastData:
    def _base(self, **over):
        d = dict(period=date(2026, 12, 1), forecast_amount=1000.0,
                 confidence=0.85, model_version="v1.2")
        d.update(over)
        return ForecastData(**d)

    def test_accepts_valid(self):
        f = self._base()
        assert f.forecast_amount == 1000.0
        assert f.confidence == 0.85

    def test_confidence_must_be_0_to_1(self):
        with pytest.raises(ValidationError):
            self._base(confidence=-0.1)
        with pytest.raises(ValidationError):
            self._base(confidence=1.1)

    def test_confidence_boundaries(self):
        assert self._base(confidence=0.0).confidence == 0.0
        assert self._base(confidence=1.0).confidence == 1.0

    def test_forecast_amount_must_be_non_negative(self):
        with pytest.raises(ValidationError):
            self._base(forecast_amount=-1.0)

    def test_forecast_amount_zero_ok(self):
        assert self._base(forecast_amount=0.0).forecast_amount == 0.0

    def test_model_version_required(self):
        with pytest.raises(ValidationError):
            self._base(model_version="")

    def test_model_version_rejects_over_40(self):
        with pytest.raises(ValidationError):
            self._base(model_version="a" * 41)

    def test_model_version_accepts_exactly_40(self):
        f = self._base(model_version="a" * 40)
        assert len(f.model_version) == 40

    def test_period_required(self):
        with pytest.raises(ValidationError):
            ForecastData(forecast_amount=1.0, confidence=0.5, model_version="v1")

    def test_work_and_source_optional(self):
        uid = uuid4()
        f = self._base(work_id=uid, source_id=uid)
        assert f.work_id == uid
        assert f.source_id == uid

    def test_extra_forbidden(self):
        with pytest.raises(ValidationError):
            self._base(unexpected=True)
