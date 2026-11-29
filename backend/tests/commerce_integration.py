"""Integration checks for the PHASE 14 commerce module (requires a migrated DB).

Seeds one MFA-enrolled administrator + an artist/work/operator (for quota +
export), then exercises:
  * plan catalog (create + list),
  * subscription (set + get, with plan join),
  * quotas (live-computed: users/works/operators vs plan limits),
  * demo instance (synthetic data, no affiliation),
  * contract acceptance (CGU/SLA),
  * data export (réversibilité — JSON of artists/works/operators).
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
    artist = uuid4()
    work = uuid4()
    operator = uuid4()
    plan_id = uuid4()
    email_a = f"{acc_a}@example.invalid"
    password = "integration-test-password"
    with admin.begin() as conn:
        conn.execute(text("INSERT INTO organizations(id,slug,name) VALUES (:id,:slug,'Commerce test')"),
                     {"id": org, "slug": str(org)})
        conn.execute(text("INSERT INTO accounts(id,email,password_hash) VALUES (:id,:email,:hash)"),
                     {"id": acc_a, "email": email_a, "hash": hasher.hash(password)})
        conn.execute(text("INSERT INTO memberships(account_id,organization_id,role) VALUES (:id,:org,'admin')"),
                     {"id": acc_a, "org": org})
        # Pre-seed a global catalog plan (DSIG-only writes — institution admin can't create plans).
        conn.execute(text("""INSERT INTO saas_plans(id,organization_id,name,tier,price_minor,currency,billing_cycle,module_set,max_users,max_works,storage_gb,active)
            VALUES (:id,NULL,'Pro Africa','pro',50000,'XOF','monthly',CAST(:modules AS json),25,10000,20,true)"""),
            {"id": plan_id, "modules": '{"field":true,"media":true,"finance":true}'})
        conn.execute(text("INSERT INTO artists(id,organization_id,member_number,legal_name,status) VALUES (:id,:org,'M-COM-001','Commerce Artist','active')"),
                     {"id": artist, "org": org})
        conn.execute(text("""INSERT INTO works(id,organization_id,reference,title,category,primary_artist_id,status)
            VALUES (:id,:org,'W-COM-001','Commerce Song','music',:artist,'registered')"""),
            {"id": work, "org": org, "artist": artist})
        conn.execute(text("INSERT INTO operators(id,organization_id,reference,name,category) VALUES (:id,:org,'OP-COM-001','Commerce Radio','radio')"),
                     {"id": operator, "org": org})

    try:
        with TestClient(app) as client:
            headers, _ = _enroll(client, email_a, password, org)

            # 1. Plan catalog — institution admin can READ but NOT create (DSIG-only).
            create_attempt = client.post("/api/v1/commerce/plans", headers=headers,
                               json={"name": "Should Fail", "tier": "free", "module_set": {}})
            assert create_attempt.status_code == 403, create_attempt.text
            plans = client.get("/api/v1/commerce/plans", headers=headers).json()
            assert any(p["tier"] == "pro" for p in plans), plans

            # 2. Subscription — institution admin can only start trialing (not active/paid).
            sub = client.post("/api/v1/commerce/subscriptions", headers=headers,
                              json={"plan_id": str(plan_id), "status": "trialing"}).json()
            assert sub["status"] == "trialing", sub
            active_attempt = client.post("/api/v1/commerce/subscriptions", headers=headers,
                              json={"plan_id": str(plan_id), "status": "active"})
            assert active_attempt.status_code == 403, active_attempt.text
            sub_get = client.get("/api/v1/commerce/subscriptions", headers=headers).json()
            assert sub_get["plan_name"] == "Pro Africa" and sub_get["tier"] == "pro", sub_get

            # 3. Quotas (live-computed).
            q = client.get("/api/v1/commerce/quotas", headers=headers).json()
            assert q["plan_id"] == str(plan_id), q
            qmap = {item["resource"]: item for item in q["quotas"]}
            assert qmap["users"]["used"] == 1 and qmap["users"]["limit"] == 25, q
            assert qmap["works"]["used"] == 1 and qmap["works"]["limit"] == 10000, q

            # 4. Demo instance (synthetic, no affiliation).
            demo = client.post("/api/v1/commerce/demo", headers=headers).json()
            assert demo["template"] == "bgda_synthetic" and "no official logo" in demo["note"].lower(), demo

            # 5. Contract acceptance (CGU).
            ctr = client.post("/api/v1/commerce/contracts", headers=headers,
                              json={"contract_type": "cgu", "version": "2026.1"}).json()
            assert ctr["contract_type"] == "cgu" and ctr["version"] == "2026.1", ctr
            ctrs = client.get("/api/v1/commerce/contracts", headers=headers).json()
            assert any(c["contract_type"] == "cgu" for c in ctrs), ctrs

            # 6. Data export (réversibilité).
            exp = client.get("/api/v1/commerce/export", headers=headers)
            assert exp.status_code == 200 and exp.headers["content-type"].startswith("application/json"), exp.text
            data = exp.json()
            assert data["organization_id"] == str(org), data
            assert any(a["member_number"] == "M-COM-001" for a in data["artists"]), data
            assert any(w["title"] == "Commerce Song" for w in data["works"]), data
            assert any(o["name"] == "Commerce Radio" for o in data["operators"]), data

            print("Commerce integration PASS: catalog read-only (create=403), subscription (trialing, active=403), "
                  "quotas (live users/works), demo (synthetic), contract (cgu), export (réversibilité JSON)")
    finally:
        with admin.begin() as conn:
            for t in ["saas_contracts", "saas_demo_instances", "saas_quota_usage", "saas_subscriptions"]:
                conn.execute(text(f"DELETE FROM {t} WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM saas_plans WHERE tier='pro'"), {})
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
