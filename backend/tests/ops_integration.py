"""Integration checks for the PHASE 13 ops module (requires a migrated DB).

Seeds one MFA-enrolled administrator, then exercises:
  * live health (DB ping latency_ms + component history),
  * health-check record + list,
  * supervision metrics (disk, cpu, load),
  * backup-run ledger (record + list + filter by env),
  * env config (3 isolated envs, ports 8500/8501/8502, Caddy, REC restriction).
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
        conn.execute(text("INSERT INTO organizations(id,slug,name) VALUES (:id,:slug,'Ops test')"),
                     {"id": org, "slug": str(org)})
        conn.execute(text("INSERT INTO accounts(id,email,password_hash) VALUES (:id,:email,:hash)"),
                     {"id": acc_a, "email": email_a, "hash": hasher.hash(password)})
        conn.execute(text("INSERT INTO memberships(account_id,organization_id,role) VALUES (:id,:org,'admin')"),
                     {"id": acc_a, "org": org})

    try:
        with TestClient(app) as client:
            headers, _ = _enroll(client, email_a, password, org)

            # 1. Live health (DB ping latency_ms).
            h = client.get("/api/v1/ops/health", headers=headers).json()
            assert h["database"]["status"] == "ok" and h["database"]["latency_ms"] >= 0, h

            # 2. Health-check record + list (component history).
            hc = client.post("/api/v1/ops/health/check", headers=headers,
                             json={"component": "storage", "status": "ok", "detail": "disk 40%",
                                   "latency_ms": 5}).json()
            assert hc["component"] == "storage", hc
            h2 = client.get("/api/v1/ops/health", headers=headers).json()
            assert any(c["component"] == "storage" for c in h2["components"]), h2

            # 3. Supervision metrics (disk, cpu, load).
            s = client.get("/api/v1/ops/supervision", headers=headers).json()
            assert s["disk"]["total_gb"] > 0 and s["disk"]["used_pct"] >= 0, s
            assert s["cpu_count"] >= 1, s

            # 4. Backup-run ledger (record + list + filter by env).
            bk = client.post("/api/v1/ops/backups", headers=headers,
                             json={"env": "prod", "kind": "full", "status": "success",
                                   "size_bytes": 1048576, "duration_seconds": 45,
                                   "checksum": "a" * 64}).json()
            assert bk["env"] == "prod" and bk["status"] == "success", bk
            bks = client.get("/api/v1/ops/backups", headers=headers, params={"env": "prod"}).json()
            assert any(b["id"] == bk["id"] for b in bks), bks

            # 5. Env config (3 isolated envs, ports, Caddy, REC restriction).
            env = client.get("/api/v1/ops/env", headers=headers).json()
            ports = {e["name"]: e["port"] for e in env["environments"]}
            assert ports == {"dev": 8500, "rec": 8501, "prod": 8502}, env
            assert env["reverse_proxy"] == "Caddy (Caddyfile in ops/)", env
            assert "VPN/IP allowlist" in env["rec_restriction"], env
            assert env["production_intervention"].startswith("requires explicit authorization"), env

            print("Ops integration PASS: live DB ping, health-check record+history, supervision metrics, "
                  "backup ledger (prod filter), env config (3 isolated ports + Caddy + REC restriction)")
    finally:
        with admin.begin() as conn:
            for t in ["ops_backup_runs", "ops_health_checks"]:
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
