"""Integration checks for the PHASE 9 data-warehouse module (requires a migrated DB).

Seeds one MFA-enrolled administrator + source data (artist, work, operator,
media observation), then exercises:
  * refresh_dimensions ETL -> dimension records populated (SCD snapshot),
  * refresh_facts ETL -> fact_broadcast populated (dedup by observation_id),
  * refresh_kpis ETL -> KPI snapshots (broadcasts_count, invoiced_minor_total, ...),
  * idempotence: re-running refresh_dimensions -> 'skipped' (same checksum),
  * dimension/fact/kpi/dashboard reads,
  * data catalog add + list,
  * CSV export of fact rows.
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
    obs = uuid4()
    email_a = f"{acc_a}@example.invalid"
    password = "integration-test-password"
    with admin.begin() as conn:
        conn.execute(text("INSERT INTO organizations(id,slug,name) VALUES (:id,:slug,'DW test')"),
                     {"id": org, "slug": str(org)})
        conn.execute(text("INSERT INTO accounts(id,email,password_hash) VALUES (:id,:email,:hash)"),
                     {"id": acc_a, "email": email_a, "hash": hasher.hash(password)})
        conn.execute(text("INSERT INTO memberships(account_id,organization_id,role) VALUES (:id,:org,'admin')"),
                     {"id": acc_a, "org": org})
        conn.execute(text("INSERT INTO artists(id,organization_id,member_number,legal_name,status) VALUES (:id,:org,'M-001','Ayant droit test','active')"),
                     {"id": artist, "org": org})
        conn.execute(text("""INSERT INTO works(id,organization_id,reference,title,category,primary_artist_id,status)
            VALUES (:id,:org,'W-001','DW Song','music',:artist,'registered')"""),
            {"id": work, "org": org, "artist": artist})
        conn.execute(text("INSERT INTO operators(id,organization_id,reference,name,category) VALUES (:id,:org,'RADIO-1','Outside','radio')"),
                     {"id": operator, "org": org})
        conn.execute(text("""INSERT INTO media_observations(id,organization_id,operator_id,external_reference,aired_at,duration_seconds,reported_title,reported_artist,created_by)
            VALUES (:id,:org,:op,'DW-BROADCAST-1',:aired,180,'DW Song','Ayant droit test',:actor)"""),
            {"id": obs, "org": org, "op": operator,
             "aired": datetime.now(timezone.utc) - timedelta(hours=2), "actor": acc_a})

    try:
        with TestClient(app) as client:
            headers, _ = _enroll(client, email_a, password, org)

            # 1. refresh_dimensions -> 3 dim records (artist + work + operator).
            rd = client.post("/api/v1/dw/pipelines/refresh_dimensions/run", headers=headers).json()
            assert rd["status"] == "completed" and rd["rows_processed"] == 3, rd
            dims = client.get("/api/v1/dw/dimensions/artist", headers=headers).json()
            assert any(d["artist_id"] == str(artist) and d["valid_to"] is None for d in dims), dims

            # 2. refresh_facts -> 1 fact_broadcast (dedup by observation_id).
            rf = client.post("/api/v1/dw/pipelines/refresh_facts/run", headers=headers).json()
            assert rf["status"] == "completed" and rf["rows_processed"] >= 1, rf
            facts = client.get("/api/v1/dw/facts/broadcast", headers=headers).json()
            assert any(f["observation_id"] == str(obs) for f in facts), facts

            # 3. refresh_kpis -> KPI snapshots.
            rk = client.post("/api/v1/dw/pipelines/refresh_kpis/run", headers=headers).json()
            assert rk["status"] == "completed" and rk["rows_processed"] == 6, rk
            kpis = client.get("/api/v1/dw/kpis", headers=headers).json()
            kpi_names = {k["kpi_name"] for k in kpis}
            assert {"broadcasts_count", "invoices_count", "invoiced_minor_total", "works_registered"} <= kpi_names, kpis

            # 4. Idempotence: re-run refresh_dimensions -> 'skipped' (same checksum).
            rd2 = client.post("/api/v1/dw/pipelines/refresh_dimensions/run", headers=headers).json()
            assert rd2["status"] == "skipped" and rd2["rows_processed"] == 0, rd2

            # 5. Dashboard aggregates KPIs + recent runs.
            dash = client.get("/api/v1/dw/dashboard", headers=headers).json()
            assert dash["kpis"].get("broadcasts_count") == 1, dash
            assert dash["kpis"].get("works_registered") == 1, dash
            assert any(r["pipeline_name"] == "refresh_kpis" and r["status"] == "completed" for r in dash["recent_runs"]), dash

            # 6. Pipeline run history.
            runs = client.get("/api/v1/dw/pipelines/runs", headers=headers,
                              params={"pipeline": "refresh_dimensions"}).json()
            assert any(r["status"] == "completed" for r in runs) and any(r["status"] == "skipped" for r in runs), runs

            # 7. Data catalog add + list.
            cat = client.post("/api/v1/dw/catalog", headers=headers,
                              json={"table_name": "dw_fact_invoice", "kind": "fact",
                                    "description": "Invoiced amounts per license", "owner_role": "manager",
                                    "sensitivity": "confidential"}).json()
            assert cat["kind"] == "fact" and cat["sensitivity"] == "confidential", cat
            catalog = client.get("/api/v1/dw/catalog", headers=headers).json()
            assert any(c["table_name"] == "dw_fact_invoice" for c in catalog), catalog

            # 8. CSV export of fact_broadcast.
            exp = client.get("/api/v1/dw/export", headers=headers, params={"fact": "broadcast"})
            assert exp.status_code == 200 and exp.headers["content-type"].startswith("text/csv"), exp.text
            assert "observation_id" in exp.text, exp.text

            print("Data warehouse integration PASS: refresh_dimensions/facts/kpis ETL, idempotence (skipped), "
                  "dims/facts/kpis/dashboard reads, catalog, CSV export")
    finally:
        with admin.begin() as conn:
            for t in ["dw_kpi_snapshots", "dw_data_catalog", "dw_pipeline_runs",
                      "dw_fact_broadcast", "dw_fact_invoice", "dw_fact_distribution",
                      "dw_dim_period", "dw_dim_operator", "dw_dim_work", "dw_dim_artist"]:
                conn.execute(text(f"DELETE FROM {t} WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM media_observations WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM works WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM artists WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM operators WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM audit_events WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM auth_sessions WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM mfa_recovery_codes WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM account_mfa WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM memberships WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM accounts WHERE id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM organizations WHERE id=:org"), {"org": org})


if __name__ == "__main__":
    main()
