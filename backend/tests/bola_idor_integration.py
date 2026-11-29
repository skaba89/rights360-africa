"""PHASE 2b — BOLA/IDOR negative integration checks (OWASP A01).

Verifies Broken Object Level Authorization / Insecure Direct Object Reference
protection: an authenticated admin in org A CANNOT read or reference org B's
resources by guessing/using B's object IDs. Protection is structural via
tenant_transaction (sets app.tenant_id) + RLS (organization_id scoping) on
every query — a request from A for B's artist/work ID returns 404, never the
data. Also verifies A cannot reference B's artist as a foreign key when
creating a work.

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
    acc_a = uuid4()
    artist_a, artist_b = uuid4(), uuid4()
    work_a, work_b = uuid4(), uuid4()
    email_a = f"{acc_a}@example.invalid"
    password = "integration-test-password"
    with admin.begin() as conn:
        for oid in (org_a, org_b):
            conn.execute(text("INSERT INTO organizations(id,slug,name) VALUES (:id,:slug,'BOLA tenant')"),
                         {"id": oid, "slug": str(oid)})
        conn.execute(text("INSERT INTO accounts(id,email,password_hash) VALUES (:id,:email,:hash)"),
                     {"id": acc_a, "email": email_a, "hash": hasher.hash(password)})
        conn.execute(text("INSERT INTO memberships(account_id,organization_id,role) VALUES (:id,:org,'admin')"),
                     {"id": acc_a, "org": org_a})
        # Enable the artists + works modules for org A (require_enabled_module checks
        # tenant_modules.enabled AND module_entitlements.granted).
        for mod in ("artists", "works", "licenses", "royalties"):
            conn.execute(text("INSERT INTO tenant_modules(organization_id,module_key,enabled) VALUES (:org,:mod,true) ON CONFLICT DO NOTHING"),
                         {"org": org_a, "mod": mod})
            conn.execute(text("INSERT INTO module_entitlements(organization_id,module_key,granted) VALUES (:org,:mod,true) ON CONFLICT DO NOTHING"),
                         {"org": org_a, "mod": mod})
        # Org A artist + work (A owns these).
        conn.execute(text("INSERT INTO artists(id,organization_id,member_number,legal_name,status) VALUES (:id,:org,'M-BOL-A','Alpha Artist','active')"),
                     {"id": artist_a, "org": org_a})
        conn.execute(text("""INSERT INTO works(id,organization_id,reference,title,category,primary_artist_id,status)
            VALUES (:id,:org,'W-BOL-A','Alpha Song','music',:artist,'registered')"""),
            {"id": work_a, "org": org_a, "artist": artist_a})
        # Org B artist + work (A must NOT see these).
        conn.execute(text("INSERT INTO artists(id,organization_id,member_number,legal_name,status) VALUES (:id,:org,'M-BOL-B','Beta Artist','active')"),
                     {"id": artist_b, "org": org_b})
        conn.execute(text("""INSERT INTO works(id,organization_id,reference,title,category,primary_artist_id,status)
            VALUES (:id,:org,'W-BOL-B','Beta Song','music',:artist,'registered')"""),
            {"id": work_b, "org": org_b, "artist": artist_b})

    try:
        with TestClient(app) as client:
            headers_a, _ = _enroll(client, email_a, password, org_a)

            # 1. BOLA/IDOR — A CANNOT read B's artist by ID (must be 404, never the data).
            r = client.get(f"/api/v1/artists/{artist_b}", headers=headers_a)
            assert r.status_code == 404, f"BOLA leak: A read B's artist -> {r.status_code} {r.text}"
            assert "Beta Artist" not in r.text, f"BOLA data leak in body: {r.text}"

            # 2. BOLA/IDOR — A CANNOT read B's work by ID.
            r = client.get(f"/api/v1/works/{work_b}", headers=headers_a)
            assert r.status_code == 404, f"BOLA leak: A read B's work -> {r.status_code} {r.text}"
            assert "Beta Song" not in r.text, f"BOLA data leak in body: {r.text}"

            # 3. Positive control — A CAN read their own artist + work.
            r = client.get(f"/api/v1/artists/{artist_a}", headers=headers_a)
            assert r.status_code == 200 and "Alpha Artist" in r.text, r.text
            r = client.get(f"/api/v1/works/{work_a}", headers=headers_a)
            assert r.status_code == 200 and "Alpha Song" in r.text, r.text

            # 4. BOLA via foreign-key reference — A cannot create a work referencing B's artist.
            r = client.post("/api/v1/works", headers=headers_a,
                            json={"reference": "W-BOL-FK", "title": "FK Abuse", "category": "music",
                                  "primary_artist_id": str(artist_b), "status": "registered"})
            assert r.status_code in (404, 422), f"BOLA FK leak: A referenced B's artist -> {r.status_code} {r.text}"

            # 5. BOLA on list — A's artist list does NOT include B's artist.
            listed = client.get("/api/v1/artists", headers=headers_a).json()
            ids = {str(item.get("id")) for item in (listed if isinstance(listed, list) else listed.get("items", []))}
            assert str(artist_b) not in ids, f"BOLA list leak: B's artist in A's list {listed}"
            assert str(artist_a) in ids, f"positive control failed: A's artist missing from own list"

            print("BOLA/IDOR integration PASS: A can't read B's artist/work by ID (404), "
                  "can't reference B's artist as FK (404/422), A's list excludes B, positive controls OK")
    finally:
        with admin.begin() as conn:
            for oid in (org_a, org_b):
                conn.execute(text("DELETE FROM works WHERE organization_id=:org"), {"org": oid})
                conn.execute(text("DELETE FROM artists WHERE organization_id=:org"), {"org": oid})
                conn.execute(text("DELETE FROM audit_events WHERE organization_id=:org"), {"org": oid})
            conn.execute(text("DELETE FROM module_entitlements WHERE organization_id=:org"), {"org": org_a})
            conn.execute(text("DELETE FROM tenant_modules WHERE organization_id=:org"), {"org": org_a})
            conn.execute(text("DELETE FROM auth_sessions WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM mfa_recovery_codes WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM account_mfa WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM memberships WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM accounts WHERE id=:a"), {"a": acc_a})
            for oid in (org_a, org_b):
                conn.execute(text("DELETE FROM organizations WHERE id=:org"), {"org": oid})


if __name__ == "__main__":
    main()
