"""Integration checks for the PHASE 11 UX module (requires a migrated DB).

Seeds one MFA-enrolled administrator + an artist, work, operator, then exercises:
  * notification create (for self) + list + unread-count + mark-read + read-all,
  * user preferences (PUT language=en/theme=dark + GET round-trip),
  * global search (artists/works/operators by name/title/reference).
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
    email_a = f"{acc_a}@example.invalid"
    password = "integration-test-password"
    with admin.begin() as conn:
        conn.execute(text("INSERT INTO organizations(id,slug,name) VALUES (:id,:slug,'UX test')"),
                     {"id": org, "slug": str(org)})
        conn.execute(text("INSERT INTO accounts(id,email,password_hash) VALUES (:id,:email,:hash)"),
                     {"id": acc_a, "email": email_a, "hash": hasher.hash(password)})
        conn.execute(text("INSERT INTO memberships(account_id,organization_id,role) VALUES (:id,:org,'admin')"),
                     {"id": acc_a, "org": org})
        conn.execute(text("INSERT INTO artists(id,organization_id,member_number,legal_name,status) VALUES (:id,:org,'M-UX-001','Alpha Artist','active')"),
                     {"id": artist, "org": org})
        conn.execute(text("""INSERT INTO works(id,organization_id,reference,title,category,primary_artist_id,status)
            VALUES (:id,:org,'W-UX-001','Sunset Song','music',:artist,'registered')"""),
            {"id": work, "org": org, "artist": artist})
        conn.execute(text("INSERT INTO operators(id,organization_id,reference,name,category) VALUES (:id,:org,'OP-UX-001','Beta Radio','radio')"),
                     {"id": operator, "org": org})

    try:
        with TestClient(app) as client:
            headers, _ = _enroll(client, email_a, password, org)

            # 1. Notifications: create (for self) + list + unread-count.
            n = client.post("/api/v1/notifications", headers=headers,
                            json={"account_id": str(acc_a), "kind": "warning",
                                  "title": "License expiring", "body": "Renew within 30 days"}).json()
            nid = n["id"]
            assert n["kind"] == "warning", n
            uc = client.get("/api/v1/notifications/unread-count", headers=headers).json()
            assert uc["unread"] == 1, uc
            listed = client.get("/api/v1/notifications", headers=headers).json()
            assert len(listed) == 1 and listed[0]["read"] is False, listed

            # 2. Mark read + read-all.
            mr = client.post(f"/api/v1/notifications/{nid}/read", headers=headers).json()
            assert mr["read"] is True, mr
            client.post("/api/v1/notifications", headers=headers,
                        json={"account_id": str(acc_a), "kind": "info", "title": "Welcome", "body": ""})
            ra = client.post("/api/v1/notifications/read-all", headers=headers).json()
            assert ra["marked_read"] == 1, ra
            assert client.get("/api/v1/notifications/unread-count", headers=headers).json()["unread"] == 0

            # 3. Preferences round-trip (default fr/light -> en/dark).
            prefs0 = client.get("/api/v1/notifications/preferences", headers=headers).json()
            assert prefs0["language"] == "fr" and prefs0["theme"] == "light", prefs0
            prefs1 = client.put("/api/v1/notifications/preferences", headers=headers,
                                json={"language": "en", "theme": "dark"}).json()
            assert prefs1["language"] == "en" and prefs1["theme"] == "dark", prefs1
            prefs2 = client.get("/api/v1/notifications/preferences", headers=headers).json()
            assert prefs2["language"] == "en" and prefs2["theme"] == "dark", prefs2

            # 4. Global search — finds the artist, work, operator.
            s1 = client.get("/api/v1/search", headers=headers, params={"q": "Alpha"}).json()
            assert s1["total"] >= 1 and any(a["legal_name"] == "Alpha Artist" for a in s1["results"]["artists"]), s1
            s2 = client.get("/api/v1/search", headers=headers, params={"q": "Sunset"}).json()
            assert any(w["title"] == "Sunset Song" for w in s2["results"]["works"]), s2
            s3 = client.get("/api/v1/search", headers=headers, params={"q": "Beta"}).json()
            assert any(o["name"] == "Beta Radio" for o in s3["results"]["operators"]), s3
            s4 = client.get("/api/v1/search", headers=headers, params={"q": "NONEXISTENT-XYZ"}).json()
            assert s4["total"] == 0, s4

            print("UX integration PASS: notifications CRUD + unread-count + read-all, preferences round-trip (en/dark), "
                  "global search (artists/works/operators)")
    finally:
        with admin.begin() as conn:
            conn.execute(text("DELETE FROM notifications WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM user_preferences WHERE organization_id=:org"), {"org": org})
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
