"""Integration checks for the PHASE 10 interop module (requires a migrated DB).

Seeds one MFA-enrolled administrator, then exercises:
  * CSV import -> accepted rows + import report (status completed/partial),
  * re-import same CSV -> all rejected (duplicate member_number),
  * import reports list,
  * CSV export of artists (includes imported rows),
  * partner API client registry (add + list),
  * outgoing webhook (add + test -> 'skipped' delivery, no real HTTP),
  * DDEX/WIPO standards info (no certification claimed).
Wired into the ``docker`` CI job.
"""
import os
import time
from uuid import uuid4
import pyotp
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.auth import hasher
from app.db import get_engine
from app.main import app

CSV_BODY = "member_number,legal_name\nM-INTEROP-001,Ayant droit A\nM-INTEROP-002,Ayant droit B\nM-INTEROP-002,Ayant droit B dup\n"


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
    email_a = f"{acc_a}@example.invalid"
    password = "integration-test-password"
    with admin.begin() as conn:
        conn.execute(text("INSERT INTO organizations(id,slug,name) VALUES (:id,:slug,'Interop test')"),
                     {"id": org, "slug": str(org)})
        conn.execute(text("INSERT INTO accounts(id,email,password_hash) VALUES (:id,:email,:hash)"),
                     {"id": acc_a, "email": email_a, "hash": hasher.hash(password)})
        conn.execute(text("INSERT INTO memberships(account_id,organization_id,role) VALUES (:id,:org,'admin')"),
                     {"id": acc_a, "org": org})

    try:
        with TestClient(app) as client:
            headers, _ = _enroll(client, email_a, password, org)

            # 1. CSV import -> 2 accepted, 1 rejected (duplicate within the CSV).
            imp = client.post("/api/v1/interop/imports/csv", headers={**headers, "content-type": "text/csv"},
                              params={"source_name": "test-artists.csv"}, content=CSV_BODY).json()
            assert imp["accepted"] == 2 and imp["rejected"] == 1, imp
            assert imp["status"] == "partial", imp

            # 2. Re-import same CSV -> all rejected (duplicate member_number).
            imp2 = client.post("/api/v1/interop/imports/csv", headers={**headers, "content-type": "text/csv"},
                               params={"source_name": "test-artists.csv"}, content=CSV_BODY).json()
            assert imp2["accepted"] == 0 and imp2["rejected"] == 3, imp2
            assert imp2["status"] == "failed", imp2

            # 3. Import reports list.
            reports = client.get("/api/v1/interop/imports/reports", headers=headers).json()
            assert len(reports) == 2 and any(r["source_format"] == "csv" for r in reports), reports

            # 4. CSV export includes the 2 imported artists.
            exp = client.get("/api/v1/interop/exports/artists.csv", headers=headers)
            assert exp.status_code == 200 and "M-INTEROP-001" in exp.text and "M-INTEROP-002" in exp.text, exp.text

            # 5. Partner registry.
            partner = client.post("/api/v1/interop/partners", headers=headers,
                                  json={"name": "ACUM", "api_version": "v2",
                                        "base_url": "https://acum.example/api",
                                        "standard": "wipo_connect", "active": False}).json()
            assert partner["api_version"] == "v2" and partner["standard"] == "wipo_connect", partner
            partners = client.get("/api/v1/interop/partners", headers=headers).json()
            assert any(p["name"] == "ACUM" for p in partners), partners

            # 6. Webhook + test (skipped delivery, no real HTTP).
            wh = client.post("/api/v1/interop/webhooks", headers=headers,
                             json={"event": "artist.created", "target_url": "https://hook.example/cb",
                                   "secret": "a-very-long-secret-16"}).json()
            wid = wh["id"]
            test = client.post(f"/api/v1/interop/webhooks/{wid}/test", headers=headers).json()
            assert test["delivery_status"] == "skipped" and "interop_partner_access_enabled" in test["reason"], test

            # 7. Standards info (no certification claimed).
            std = client.get("/api/v1/interop/standards", headers=headers).json()
            assert std["certification_claimed"] is False, std
            assert any(s["code"] == "wipo_connect" and s["status"] == "not_connected" for s in std["supported"]), std

            print("Interop integration PASS: CSV import+duplicates, reports, CSV export, partners, "
                  "webhook test (skipped), standards (no certification)")
    finally:
        with admin.begin() as conn:
            for t in ["interop_webhook_deliveries", "interop_webhooks", "interop_partners", "interop_import_reports"]:
                conn.execute(text(f"DELETE FROM {t} WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM artists WHERE organization_id=:org AND member_number LIKE 'M-INTEROP-%'"), {"org": org})
            conn.execute(text("DELETE FROM audit_events WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM auth_sessions WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM mfa_recovery_codes WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM account_mfa WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM memberships WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM accounts WHERE id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM organizations WHERE id=:org"), {"org": org})


if __name__ == "__main__":
    main()
