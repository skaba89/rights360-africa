"""Integration checks for the PHASE 7 field-mobile module (requires a migrated DB).

Seeds one MFA-enrolled administrator with the 'field_control' module enabled +
one operator with an active license, then exercises:
  * device enrollment + revocation,
  * mission creation + stops + status transitions,
  * visit submission linked to a mission + device -> license_status derived
    ('valid' when an active license covers the visit date),
  * visit attachment upload (photo, content-addressed, dedup),
  * visit signature (signed constat),
  * sync conflict reporting + resolution,
  * list surfaces (missions, devices, conflicts).
Wired into the ``docker`` CI job.
"""
import os
import time
import hashlib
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
    operator = uuid4()
    license_id = uuid4()
    email_a = f"{acc_a}@example.invalid"
    password = "integration-test-password"
    with admin.begin() as conn:
        conn.execute(text("INSERT INTO organizations(id,slug,name) VALUES (:id,:slug,'Field test')"),
                     {"id": org, "slug": str(org)})
        conn.execute(text("INSERT INTO accounts(id,email,password_hash) VALUES (:id,:email,:hash)"),
                     {"id": acc_a, "email": email_a, "hash": hasher.hash(password)})
        conn.execute(text("INSERT INTO memberships(account_id,organization_id,role) VALUES (:id,:org,'admin')"),
                     {"id": acc_a, "org": org})
        conn.execute(text("INSERT INTO tenant_modules(organization_id,module_key,enabled) VALUES (:org,'field_control',true)"), {"org": org})
        conn.execute(text("INSERT INTO module_entitlements(organization_id,module_key,granted) VALUES (:org,'field_control',true)"), {"org": org})
        conn.execute(text("INSERT INTO operators(id,organization_id,reference,name,category) VALUES (:id,:org,'RADIO-1','Outside','radio')"),
                     {"id": operator, "org": org})
        conn.execute(text("""INSERT INTO exploitation_licenses(id,organization_id,operator_id,reference,territory,usage_type,starts_on,ends_on,status)
            VALUES (:id,:org,:op,'LIC-1','CI','radio',:s,:e,'active')"""),
            {"id": license_id, "org": org, "op": operator,
             "s": date.today() - timedelta(days=30), "e": date.today() + timedelta(days=365)})

    try:
        with TestClient(app) as client:
            headers, _ = _enroll(client, email_a, password, org)

            # 1. Enroll a device.
            device = client.post("/api/v1/field/mobile/devices", headers=headers,
                                 json={"device_label": "Agent phone", "platform": "android",
                                       "fingerprint": "fp-" + str(uuid4())[:8]}).json()
            device_id = device["id"]
            assert device["platform"] == "android" and device["revoked"] is False, device

            # 2. Create a mission + a stop.
            mission = client.post("/api/v1/field/mobile/missions", headers=headers,
                                  json={"agent_id": str(acc_a), "title": "Tournée Abidjan",
                                        "planned_date": str(date.today())}).json()
            mid = mission["id"]
            assert mission["status"] == "planned", mission
            stop = client.post(f"/api/v1/field/mobile/missions/{mid}/stops", headers=headers,
                               json={"operator_id": str(operator), "sequence": 1}).json()
            assert stop["status"] == "pending", stop

            # 3. Activate the mission.
            active = client.patch(f"/api/v1/field/mobile/missions/{mid}", headers=headers,
                                  json={"status": "active"}).json()
            assert active["status"] == "active", active

            # 4. Submit a visit linked to the mission + device -> license_status=valid.
            visit_id = uuid4()
            visit = client.post("/api/v1/field-visits", headers=headers, json={
                "id": str(visit_id), "operator_id": str(operator),
                "visited_at": datetime.now(timezone.utc).isoformat(),
                "finding": "observed", "notes": "Constat routine",
                "mission_id": str(mid), "device_id": str(device_id)}).json()
            assert visit["license_status"] == "valid", visit
            assert visit["mission_id"] == mid and visit["device_id"] == device_id, visit

            # 5. Mark the stop done.
            done = client.patch(f"/api/v1/field/mobile/missions/{mid}/stops/1", headers=headers,
                                json={"status": "done"}).json()
            assert done["status"] == "done", done

            # 6. Upload a photo attachment (content-addressed, dedup).
            photo = b"fake-photo-bytes-" + os.urandom(8)
            attach = client.post(f"/api/v1/field/mobile/visits/{visit_id}/attachments",
                                 headers={**headers, "content-type": "application/octet-stream"},
                                 params={"kind": "photo"}, content=photo).json()
            assert attach["kind"] == "photo" and attach["sha256"] == hashlib.sha256(photo).hexdigest(), attach
            dup = client.post(f"/api/v1/field/mobile/visits/{visit_id}/attachments",
                              headers={**headers, "content-type": "application/octet-stream"},
                              params={"kind": "photo"}, content=photo)
            assert dup.status_code == 409, dup.text  # dedup
            listed = client.get(f"/api/v1/field/mobile/visits/{visit_id}/attachments", headers=headers).json()
            assert len(listed) == 1, listed

            # 7. Sign the visit (signed constat).
            sig_hash = hashlib.sha256(b"agent-signature").hexdigest()
            sig = client.post(f"/api/v1/field/mobile/visits/{visit_id}/signature", headers=headers,
                              json={"signature_hash": sig_hash}).json()
            assert sig["signer_role"] == "admin" and "signed_at" in sig, sig
            re_sign = client.post(f"/api/v1/field/mobile/visits/{visit_id}/signature", headers=headers,
                                  json={"signature_hash": sig_hash})
            assert re_sign.status_code == 409, re_sign.text  # one signature per visit

            # 8. Report + resolve a sync conflict.
            conflict = client.post(f"/api/v1/field/mobile/visits/{visit_id}/conflicts", headers=headers,
                                   json={"conflict_kind": "diverged", "server_payload": {"notes": "a"},
                                         "client_payload": {"notes": "b"}}).json()
            cid = conflict["id"]
            assert conflict["resolved"] is False, conflict
            resolved = client.post(f"/api/v1/field/mobile/conflicts/{cid}/resolve", headers=headers).json()
            assert "resolved_at" in resolved, resolved
            open_conflicts = client.get("/api/v1/field/mobile/conflicts", headers=headers,
                                        params={"resolved": False}).json()
            assert all(c["id"] != cid for c in open_conflicts), open_conflicts

            # 9. Mission list shows progress + revoke device.
            missions = client.get("/api/v1/field/mobile/missions", headers=headers,
                                  params={"agent_id": str(acc_a)}).json()
            assert any(m["id"] == mid and m["done"] == 1 for m in missions), missions
            rev = client.delete(f"/api/v1/field/mobile/devices/{device_id}", headers=headers)
            assert rev.status_code == 200 and rev.json()["revoked"] is True, rev.text

            print("Field module integration PASS: device enroll/revoke, mission+stops, visit license_status=valid, "
                  "attachment dedup, signature, conflict resolve, list surfaces")
    finally:
        with admin.begin() as conn:
            for t in ["field_sync_conflicts", "field_visit_signatures", "field_visit_attachments",
                      "field_visits", "field_mission_stops", "field_missions", "field_devices"]:
                conn.execute(text(f"DELETE FROM {t} WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM exploitation_licenses WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM operators WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM audit_events WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM tenant_modules WHERE organization_id=:org"), {"org": org})
            conn.execute(text("DELETE FROM module_entitlements WHERE organization_id=:org AND module_key='field_control'"), {"org": org})
            conn.execute(text("DELETE FROM auth_sessions WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM mfa_recovery_codes WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM account_mfa WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM memberships WHERE account_id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM accounts WHERE id=:a"), {"a": acc_a})
            conn.execute(text("DELETE FROM organizations WHERE id=:org"), {"org": org})


if __name__ == "__main__":
    main()
