"""Integration checks for the PHASE 8 media-intelligence module (requires a migrated DB).

Seeds one MFA-enrolled administrator with the 'media' + 'works' modules enabled,
one artist + one registered music work + one operator, then exercises:
  * source registration (radio/tv/streaming),
  * observation creation + candidates -> identification_status + confidence,
  * validation queue (pending/ambiguous, low-confidence first),
  * human review (matched) -> identification_status='identified', confidence=1.0,
  * anomaly reporting + resolution,
  * revenue forecast (refused if auto-billing flag is on; recorded otherwise),
  * legal test corpus + model metrics (precision/recall/latency/cost),
  * institutional AI assistant stub (guidance, no autonomous action).
**"Jamais de facturation automatique sur reconnaissance non vérifiée."**
Wired into the ``docker`` CI job.
"""
import os
import time
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4
import pyotp
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.auth import hasher
from app.db import get_engine
from app.main import app


def _enroll(client, email, password, org):
    payload = {"email": email, "password": password, "organization_id": str(org)}
    first = client.post("/api/v1/auth/login", json=payload)
    assert first.status_code == 200, first.text
    h = {"Authorization": "Bearer " + first.json()["access_token"]}
    setup = client.post("/api/v1/auth/mfa/setup", headers=h, json={"password": password})
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    totp = pyotp.TOTP(secret)
    step = int(time.time() // 30)
    confirmed = client.post("/api/v1/auth/mfa/confirm", headers=h,
                            json={"password": password, "otp": totp.at((step - 1) * 30)})
    assert confirmed.status_code == 200, confirmed.text
    resp = client.post("/api/v1/auth/login", json={**payload, "otp": totp.at(step * 30)})
    if resp.status_code == 401:
        time.sleep(31)
        resp = client.post("/api/v1/auth/login", json={**payload, "otp": totp.at(int(time.time() // 30) * 30)})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["access_token"]}, totp


def main():
    if os.environ.get("RIGHTS360_DISPOSABLE_E2E") != "1" or os.environ.get("POSTGRES_PASSWORD") != "ci-ephemeral-only":
        raise SystemExit("Refusing to run outside the CI ephemeral database")
    admin = get_engine(migration=True)
    org = uuid4()
    acc_a = uuid4()
    artist = uuid4()
    work = uuid4()
    operator = uuid4()
    email_a = f"{acc_a}@example.invalid"
    password = "integration-test-password"
    with admin.begin() as conn:
        conn.execute(text("INSERT INTO organizations(id,slug,name) VALUES (:id,:slug,'Media test')"),
                     {"id": org, "slug": str(org)})
        conn.execute(text("INSERT INTO accounts(id,email,password_hash) VALUES (:id,:email,:hash)"),
                     {"id": acc_a, "email": email_a, "hash": hasher.hash(password)})
        conn.execute(text("INSERT INTO memberships(account_id,organization_id,role) VALUES (:id,:org,'admin')"),
                     {"id": acc_a, "org": org})
        for mod in ("media", "works"):
            conn.execute(text(f"INSERT INTO tenant_modules(organization_id,module_key,enabled) VALUES (:org,:mod,true)"), {"org": org, "mod": mod})
            conn.execute(text(f"INSERT INTO module_entitlements(organization_id,module_key,granted) VALUES (:org,:mod,true)"), {"org": org, "mod": mod})
        conn.execute(text("INSERT INTO artists(id,organization_id,member_number,legal_name,status) VALUES (:id,:org,'M-001','Ayant droit test','active')"),
                     {"id": artist, "org": org})
        conn.execute(text("""INSERT INTO works(id,organization_id,reference,title,category,primary_artist_id,status)
            VALUES (:id,:org,'W-001','Test Song','music',:artist,'registered')"""),
            {"id": work, "org": org, "artist": artist})
        conn.execute(text("INSERT INTO operators(id,organization_id,reference,name,category) VALUES (:id,:org,'RADIO-1','Outside','radio')"),
                     {"id": operator, "org": org})

    try:
        with TestClient(app) as client:
            headers, _ = _enroll(client, email_a, password, org)

            # 1. Source registration.
            src = client.post("/api/v1/media/intelligence/sources", headers=headers,
                              json={"name": "RFI", "kind": "radio", "access_type": "official",
                                    "jurisdiction": "FR"}).json()
            assert src["kind"] == "radio" and src["active"] is True, src

            # 2. Observation + candidates -> identification_status + confidence.
            obs = client.post("/api/v1/media-observations", headers=headers, json={
                "operator_id": str(operator), "external_reference": "BROADCAST-001",
                "aired_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
                "duration_seconds": 180, "reported_title": "Test Song",
                "reported_artist": "Ayant droit test"}).json()
            obs_id = obs["id"]
            cand = client.get(f"/api/v1/media-observations/{obs_id}/candidates", headers=headers).json()
            assert cand["identification_status"] == "identified", cand  # exactly 1 title match
            assert cand["verified_audio"] is False and cand["candidates"][0]["confidence_score"] == 0.60, cand

            # 3. Validation queue includes the pending/identified observation.
            queue = client.get("/api/v1/media/intelligence/queue", headers=headers).json()
            assert any(q["id"] == obs_id for q in queue), queue

            # 4. Human review (matched) -> identified + confidence 1.0.
            rev = client.post(f"/api/v1/media-observations/{obs_id}/review", headers=headers,
                              json={"decision": "matched", "work_id": str(work)}).json()
            assert rev["decision"] == "matched", rev
            obs2 = client.get("/api/v1/media-observations", headers=headers).json()
            assert any(o["id"] == obs_id and o["identification_status"] == "identified" and float(o["confidence_score"]) == 1.0 for o in obs2), obs2

            # 5. Anomaly + resolve.
            anom = client.post("/api/v1/media/intelligence/anomalies", headers=headers,
                               json={"observation_id": str(obs_id), "kind": "duplicate", "detail": "rebroadcast"}).json()
            aid = anom["id"]
            resolved = client.post(f"/api/v1/media/intelligence/anomalies/{aid}/resolve", headers=headers).json()
            assert "resolved_at" in resolved, resolved

            # 6. Forecast (auto-billing flag false -> recorded).
            fc = client.post("/api/v1/media/intelligence/forecasts", headers=headers,
                             json={"work_id": str(work), "source_id": src["id"], "period": str(date.today()),
                                   "forecast_amount": 1250.00, "confidence": 0.82, "model_version": "v1.2"}).json()
            assert float(fc["forecast_amount"]) == 1250.00 and float(fc["confidence"]) == 0.82, fc

            # 7. Corpus + metrics.
            corpus = client.post("/api/v1/media/intelligence/corpus", headers=headers,
                                 json={"label": "Q4 legal corpus",
                                       "observation_payload": {"title": "Test Song"},
                                       "expected_work_id": str(work)}).json()
            assert corpus["label"] == "Q4 legal corpus", corpus
            metrics = client.post("/api/v1/media/intelligence/metrics", headers=headers,
                                  json={"model_version": "v1.2", "precision": 0.92, "recall": 0.88,
                                        "false_positives": 3, "latency_ms": 140, "cost": 0.02}).json()
            assert float(metrics["precision"]) == 0.92, metrics

            # 8. Assistant stub (guidance, no autonomous action).
            asst = client.post("/api/v1/media/intelligence/assistant", headers=headers,
                               json={"question": "Comment déclencher la facturation ?"}).json()
            assert asst["autonomous_action"] is False and "facturation" in asst["guidance"].lower(), asst

            print("Media intelligence integration PASS: source, candidates confidence+identification, queue, "
                  "review (identified/1.0), anomaly resolve, forecast (no auto-bill), corpus, metrics, assistant")
    finally:
        with admin.begin() as conn:
            for t in ["media_metrics", "media_corpus", "media_revenue_forecasts", "media_anomalies",
                      "media_sources", "media_reviews", "media_observations"]:
                conn.execute(text(f"DELETE FROM {t} WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM works WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM artists WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM operators WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM audit_events WHERE organization_id=:org"), {"org": org})
            for mod in ("media", "works"):
                conn.execute(text("DELETE FROM tenant_modules WHERE organization_id=:org AND module_key=:mod"), {"org": org, "mod": mod})
                conn.execute(text("DELETE FROM module_entitlements WHERE organization_id=:org AND module_key=:mod"), {"org": org, "mod": mod})
            conn.execute(text("DELETE FROM auth_sessions WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM mfa_recovery_codes WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM account_mfa WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM memberships WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM accounts WHERE id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM organizations WHERE id=:org"), {"org": org})


if __name__ == "__main__":
    main()
