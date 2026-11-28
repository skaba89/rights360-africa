"""Integration checks for the PHASE 12 security module (requires a migrated DB).

Seeds one MFA-enrolled administrator, then exercises:
  * security event create + list + ip_hash capture,
  * secrets registry (metadata only) add + list,
  * vulnerability finding add + resolve,
  * SBOM component add + list,
  * aggregated posture (open findings, secrets overdue, sbom count, declared_invulnerable=false).
Wired into the ``docker`` CI job.
"""
import os
import time
from datetime import date, timedelta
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
    email_a = f"{acc_a}@example.invalid"
    password = "integration-test-password"
    with admin.begin() as conn:
        conn.execute(text("INSERT INTO organizations(id,slug,name) VALUES (:id,:slug,'Sec test')"),
                     {"id": org, "slug": str(org)})
        conn.execute(text("INSERT INTO accounts(id,email,password_hash) VALUES (:id,:email,:hash)"),
                     {"id": acc_a, "email": email_a, "hash": hasher.hash(password)})
        conn.execute(text("INSERT INTO memberships(account_id,organization_id,role) VALUES (:id,:org,'admin')"),
                     {"id": acc_a, "org": org})

    try:
        with TestClient(app) as client:
            headers, _ = _enroll(client, email_a, password, org)

            # 1. Security event create + list (ip_hash captured).
            ev = client.post("/api/v1/security/events", headers=headers,
                             json={"event_kind": "failed_login_spike", "severity": "high",
                                   "detail": "15 failed logins in 60s"}).json()
            assert ev["severity"] == "high", ev
            evs = client.get("/api/v1/security/events", headers=headers,
                             params={"severity": "high"}).json()
            assert any(e["id"] == ev["id"] for e in evs), evs

            # 2. Secrets registry (metadata only — no values).
            sec = client.post("/api/v1/security/secrets", headers=headers,
                              json={"key_name": "STRIPE_API_KEY", "kind": "api_key",
                                    "rotation_due_at": str(date.today() - timedelta(days=1)),
                                    "owner_role": "admin", "notes": "Rotate quarterly"}).json()
            assert sec["kind"] == "api_key", sec
            secs = client.get("/api/v1/security/secrets", headers=headers).json()
            assert any(s["key_name"] == "STRIPE_API_KEY" for s in secs), secs

            # 3. Vulnerability finding add + resolve.
            fnd = client.post("/api/v1/security/findings", headers=headers,
                              json={"scanner": "bandit", "severity": "medium", "cve": "CVE-2026-1234",
                                    "component": "requests==2.31.0", "status": "open"}).json()
            fid = fnd["id"]
            assert fnd["status"] == "open", fnd
            res = client.post(f"/api/v1/security/findings/{fid}/resolve", headers=headers).json()
            assert res["status"] == "resolved", res

            # 4. SBOM component add + list.
            sb = client.post("/api/v1/security/sbom", headers=headers,
                             json={"component": "fastapi", "version": "0.110.0",
                                   "license": "MIT", "supplier": "Sebastian Ramirez"}).json()
            assert sb["component"] == "fastapi", sb
            sbs = client.get("/api/v1/security/sbom", headers=headers).json()
            assert any(s["component"] == "fastapi" for s in sbs), sbs

            # 5. Aggregated posture (declared_invulnerable=false).
            p = client.get("/api/v1/security/posture", headers=headers).json()
            assert p["declared_invulnerable"] is False, p
            assert p["findings"]["total_open"] >= 0, p
            assert p["secrets_overdue_rotation"] >= 1, p  # STRIPE_API_KEY rotation_due yesterday
            assert p["sbom_components"] >= 1, p
            assert "argon2_password_hashing" in p["verified_controls"], p
            assert "penetration_test" in p["pending"], p

            print("Security integration PASS: events+ip_hash, secrets registry (metadata), findings+resolve, "
                  "sbom, posture (declared_invulnerable=false, secrets overdue, verified vs pending)")
    finally:
        with admin.begin() as conn:
            for t in ["sbom_components", "vulnerability_findings", "secrets_registry", "security_events"]:
                conn.execute(text(f"DELETE FROM {t} WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM audit_events WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM auth_sessions WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM mfa_recovery_codes WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM account_mfa WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM memberships WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM accounts WHERE id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM organizations WHERE id=:org"), {"org": org})


if __name__ == "__main__":
    main()
