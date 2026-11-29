"""PHASE 1.2 — SaaS commercial boundary security integration checks.

Verifies the DSIG-only global catalog + paid-subscription activation boundaries:
  * Institution admin CANNOT create/modify global plans (POST /commerce/plans -> 403).
  * Institution admin CANNOT activate a paid subscription (status=active -> 403);
    only trialing is self-service.
  * Cross-tenant isolation: org A cannot see org B's subscriptions/contracts
    (enforced structurally via tenant_transaction + RLS).

Requires a migrated DB. Wired into the ``docker`` CI job.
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
                            json={"password": password, "otp": totp.at(step * 30)})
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
    org_a, org_b = uuid4(), uuid4()
    acc_a, acc_b = uuid4(), uuid4()
    plan_id = uuid4()
    email_a, email_b = f"{acc_a}@example.invalid", f"{acc_b}@example.invalid"
    password = "integration-test-password"
    with admin.begin() as conn:
        for oid, slug in ((org_a, str(org_a)), (org_b, str(org_b))):
            conn.execute(text("INSERT INTO organizations(id,slug,name) VALUES (:id,:slug,'Sec tenant')"),
                         {"id": oid, "slug": slug})
        for aid, email, oid in ((acc_a, email_a, org_a), (acc_b, email_b, org_b)):
            conn.execute(text("INSERT INTO accounts(id,email,password_hash) VALUES (:id,:email,:hash)"),
                         {"id": aid, "email": email, "hash": hasher.hash(password)})
            conn.execute(text("INSERT INTO memberships(account_id,organization_id,role) VALUES (:id,:org,'admin')"),
                         {"id": aid, "org": oid})
        # Global catalog plan (DSIG-only writes).
        conn.execute(text("""INSERT INTO saas_plans(id,organization_id,name,tier,price_minor,currency,billing_cycle,module_set,max_users,max_works,storage_gb,active)
            VALUES (:id,NULL,'Pro','pro',50000,'XOF','monthly',CAST(:modules AS json),25,10000,20,true)"""), {"id": plan_id, "modules": "{}"})
        # Org B has a contract + subscription (should NOT leak to org A).
        conn.execute(text("""INSERT INTO saas_subscriptions(id,organization_id,plan_id,status,current_period_end)
            VALUES (:id,:org,:pid,'active',now() + interval '30 days')"""),
            {"id": uuid4(), "org": org_b, "pid": plan_id})
        conn.execute(text("""INSERT INTO saas_contracts(id,organization_id,contract_type,version,accepted_by)
            VALUES (:id,:org,'cgu','2026.1',:actor)"""),
            {"id": uuid4(), "org": org_b, "actor": acc_b})

    try:
        with TestClient(app) as client:
            headers_a, _ = _enroll(client, email_a, password, org_a)

            # 1. Institution admin CANNOT create global plans (DSIG-only).
            r = client.post("/api/v1/commerce/plans", headers=headers_a,
                            json={"name": "Hack", "tier": "free", "module_set": {}})
            assert r.status_code == 403, f"expected 403, got {r.status_code} {r.text}"

            # 2. Institution admin CANNOT activate a paid subscription.
            r = client.post("/api/v1/commerce/subscriptions", headers=headers_a,
                            json={"plan_id": str(plan_id), "status": "active"})
            assert r.status_code == 403, f"expected 403 for active, got {r.status_code} {r.text}"

            # 3. Institution admin CAN start a trialing subscription (self-service).
            r = client.post("/api/v1/commerce/subscriptions", headers=headers_a,
                            json={"plan_id": str(plan_id), "status": "trialing"})
            assert r.status_code == 201, r.text
            assert r.json()["status"] == "trialing", r.json()

            # 4. Cross-tenant isolation: org A sees ONLY its own data, not org B's.
            sub_a = client.get("/api/v1/commerce/subscriptions", headers=headers_a).json()
            assert sub_a.get("status") == "trialing", sub_a  # A's own trialing sub, not B's active
            contracts_a = client.get("/api/v1/commerce/contracts", headers=headers_a).json()
            assert len(contracts_a) == 0, f"expected no contracts for org A, got {contracts_a}"  # B's contract not leaked

            print("SaaS security integration PASS: create-plan=403, active-subscription=403, "
                  "trialing=201, cross-tenant isolation (A sees own trialing sub, no leak of B's contract)")
    finally:
        with admin.begin() as conn:
            for t in ["saas_contracts", "saas_subscriptions", "saas_quota_usage", "saas_demo_instances"]:
                conn.execute(text(f"DELETE FROM {t} WHERE organization_id IN (:a,:b)"), {"a": org_a, "b": org_b})
            conn.execute(text("DELETE FROM saas_plans WHERE id=:pid"), {"pid": plan_id})
            for oid in (org_a, org_b):
                conn.execute(text("DELETE FROM audit_events WHERE organization_id=:org"), {"org": oid})
            for aid in (acc_a, acc_b):
                conn.execute(text("DELETE FROM auth_sessions WHERE account_id=:a"), {"a": aid})
                conn.execute(text("DELETE FROM mfa_recovery_codes WHERE account_id=:a"), {"a": aid})
                conn.execute(text("DELETE FROM account_mfa WHERE account_id=:a"), {"a": aid})
                conn.execute(text("DELETE FROM memberships WHERE account_id=:a"), {"a": aid})
                conn.execute(text("DELETE FROM accounts WHERE id=:a"), {"a": aid})
            for oid in (org_a, org_b):
                conn.execute(text("DELETE FROM organizations WHERE id=:org"), {"org": oid})


if __name__ == "__main__":
    main()
