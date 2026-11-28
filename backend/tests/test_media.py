"""Unit tests for the PHASE 8 media-intelligence module (no database required).

Run by the ``api`` CI job. Covers Pydantic validation (source, anomaly,
forecast, corpus, metrics, assistant payloads) and auth-gating. The behavioral
flow (sources, queue, candidates confidence, anomalies, forecasts, corpus,
metrics, assistant) is exercised against a real database by
``media_integration.py`` in the ``docker`` job.
"""
from datetime import date
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.media_intelligence import (SourceData, AnomalyData, ForecastData, CorpusData,
                                    MetricsData, AssistantQuery)


def test_source_validation():
    s = SourceData(name="RFI", kind="radio", access_type="official", jurisdiction="FR")
    assert s.kind == "radio" and s.active is True
    with pytest.raises(ValueError):
        SourceData(name="", kind="radio")
    with pytest.raises(ValueError):
        SourceData(name="x", kind="podcast")


def test_anomaly_validation():
    a = AnomalyData(kind="duplicate", detail="same fingerprint")
    assert a.observation_id is None
    with pytest.raises(ValueError):
        AnomalyData(kind="unknown")


def test_forecast_validation():
    f = ForecastData(period=date(2026, 12, 1), forecast_amount=1500.50, confidence=0.85, model_version="v1.2")
    assert f.forecast_amount == 1500.50
    with pytest.raises(ValueError):
        ForecastData(period=date(2026, 12, 1), forecast_amount=-1, confidence=0.5, model_version="v1")
    with pytest.raises(ValueError):
        ForecastData(period=date(2026, 12, 1), forecast_amount=10, confidence=1.5, model_version="v1")
    with pytest.raises(ValueError):
        ForecastData(period=date(2026, 12, 1), forecast_amount=10, confidence=0.5, model_version="")


def test_corpus_metrics_validation():
    CorpusData(label="Q4 corpus", observation_payload={"title": "X"})
    with pytest.raises(ValueError):
        CorpusData(label="", observation_payload={})
    m = MetricsData(model_version="v1.2", precision=0.92, recall=0.88, latency_ms=120)
    assert m.cost == 0.0 and m.false_positives == 0
    with pytest.raises(ValueError):
        MetricsData(model_version="v1", precision=1.5, recall=0.5, latency_ms=10)
    with pytest.raises(ValueError):
        MetricsData(model_version="v1", precision=0.5, recall=0.5, latency_ms=-1)


def test_assistant_validation():
    AssistantQuery(question="Comment facturer ?")
    with pytest.raises(ValueError):
        AssistantQuery(question="")
    with pytest.raises(ValueError):
        AssistantQuery(question="x" * 600)


def test_media_intelligence_routes_require_auth():
    for path in ("/api/v1/media/intelligence/sources", "/api/v1/media/intelligence/queue",
                 "/api/v1/media/intelligence/anomalies", "/api/v1/media/intelligence/forecasts",
                 "/api/v1/media/intelligence/corpus", "/api/v1/media/intelligence/metrics"):
        assert TestClient(app).get(path).status_code == 401, path
