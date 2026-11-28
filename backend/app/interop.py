"""PHASE 10 — Interopérabilité internationale router (`/api/v1/interop`).

CSV/Excel import + structured CSV export, import rejection reports, partner
API client registry, outgoing webhook subscriptions + delivery ledger, and a
DDEX/WIPO standards info stub — on top of the existing JSON v1 exchange
(``exchange.py``). **"Jamais d'accès partenaire inventé ni certification
internationale prétendue."** No real partner connection or webhook HTTP delivery
is performed until ``interop_partner_access_enabled`` is lifted; the /test
endpoint records a 'skipped' delivery (stub).

RBAC: exchange:read / exchange:write (existing) + interop:admin (new: partners,
webhooks). CSV import reuses exchange:write.
"""
import csv
import hashlib
import io
import json as _json
from typing import Literal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from app.billing import serialize
from app.exploitation import audit, conflict
from app.permissions import require_permission
from app.tenant import tenant_transaction

router = APIRouter(prefix="/api/v1/interop", tags=["interop"])


# ── Pydantic payloads ────────────────────────────────────────────────────────
class PartnerData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str
    api_version: Literal["v1", "v2"] = "v1"
    base_url: str | None = None
    credentials_ref: str | None = None
    standard: Literal["internal", "ddex", "wipo_connect", "cisac"] = "internal"
    active: bool = False

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        if not v or len(v) > 120:
            raise ValueError("name must be 1-120 chars")
        return v


class WebhookData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    event: Literal["artist.created", "work.created", "license.approved",
                   "payout.executed", "document.archived", "distribution.closed"]
    target_url: str
    secret: str

    @field_validator("target_url")
    @classmethod
    def _url(cls, v):
        if not v or len(v) > 500 or not v.startswith("https://"):
            raise ValueError("target_url must be a https:// URL (<=500 chars)")
        return v

    @field_validator("secret")
    @classmethod
    def _secret(cls, v):
        if len(v) < 16:
            raise ValueError("secret must be >= 16 chars")
        return v


# ── CSV import + rejection reports ──────────────────────────────────────────
@router.post("/imports/csv", status_code=201)
async def import_csv(request: Request, response: Response,
                     source_name: str = Query("", max_length=200),
                     identity=Depends(require_permission("exchange:write"))):
    raw = (await request.body()).decode("utf-8", errors="replace")
    if not raw.strip():
        raise HTTPException(422, "Empty CSV body")
    reader = csv.DictReader(io.StringIO(raw))
    if not reader.fieldnames or "member_number" not in reader.fieldnames or "legal_name" not in reader.fieldnames:
        raise HTTPException(422, "CSV must have member_number + legal_name columns")
    org = identity["organization_id"]
    accepted, rejected, errors = 0, 0, []
    report_id = uuid4()
    try:
        with tenant_transaction(org) as conn:
            for i, row in enumerate(reader, start=2):  # row 1 is header
                member = (row.get("member_number") or "").strip()
                legal = (row.get("legal_name") or "").strip()
                if not member or not legal:
                    rejected += 1
                    errors.append({"row": i, "reason": "missing member_number or legal_name"})
                    continue
                dup = conn.execute(text("SELECT 1 FROM artists WHERE organization_id=:org AND member_number=:m"),
                                   {"org": org, "m": member}).scalar_one_or_none()
                if dup:
                    rejected += 1
                    errors.append({"row": i, "member_number": member, "reason": "duplicate member_number"})
                    continue
                aid = uuid4()
                conn.execute(text("""INSERT INTO artists(id,organization_id,member_number,legal_name,status)
                    VALUES(:id,:org,:m,:legal,'pending')"""),
                    {"id": aid, "org": org, "m": member, "legal": legal})
                audit(conn, identity, "interop.csv.artist_imported", aid)
                accepted += 1
            total = accepted + rejected
            status = "completed" if rejected == 0 else ("partial" if accepted > 0 else "failed")
            conn.execute(text("""INSERT INTO interop_import_reports(id,organization_id,source_format,source_name,
                total_rows,accepted_rows,rejected_rows,report_json,status,created_by)
                VALUES(:id,:org,'csv',:src,:total,:acc,:rej,CAST(:report AS json),:status,:actor)"""),
                {"id": report_id, "org": org, "src": source_name, "total": total, "acc": accepted,
                 "rej": rejected, "report": _json.dumps({"errors": errors[:100], "error_count": len(errors)}),
                 "status": status, "actor": identity["account_id"]})
    except IntegrityError as exc:
        conflict(exc)
    response.headers["Cache-Control"] = "no-store"
    return {"report_id": str(report_id), "total": total, "accepted": accepted,
            "rejected": rejected, "status": status, "errors": errors[:50]}


@router.get("/imports/reports")
def list_import_reports(response: Response, limit: int = Query(50, ge=1, le=200),
                        identity=Depends(require_permission("exchange:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, source_format, source_name, total_rows, accepted_rows,
            rejected_rows, status, created_at FROM interop_import_reports
            WHERE organization_id=:org ORDER BY created_at DESC LIMIT :limit"""),
            {"org": identity["organization_id"], "limit": limit}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


# ── Structured CSV export ───────────────────────────────────────────────────
@router.get("/exports/artists.csv")
def export_artists_csv(response: Response, limit: int = Query(1000, ge=1, le=10000),
                       identity=Depends(require_permission("exchange:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT member_number, legal_name, COALESCE(stage_name,'') AS stage_name, status
            FROM artists WHERE organization_id=:org ORDER BY member_number LIMIT :limit"""),
            {"org": identity["organization_id"], "limit": limit}).mappings().all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["member_number", "legal_name", "stage_name", "status"])
    for r in rows:
        writer.writerow([r["member_number"], r["legal_name"], r["stage_name"], r["status"]])
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="artists.csv"',
                             "Cache-Control": "no-store"})


# ── Partner API client registry ─────────────────────────────────────────────
@router.get("/partners")
def list_partners(response: Response, identity=Depends(require_permission("interop:admin"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, name, api_version, base_url, standard, active, created_at
            FROM interop_partners WHERE organization_id=:org ORDER BY created_at DESC"""),
            {"org": identity["organization_id"]}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/partners", status_code=201)
def add_partner(payload: PartnerData, response: Response,
                identity=Depends(require_permission("interop:admin"))):
    pid = uuid4()
    try:
        with tenant_transaction(identity["organization_id"]) as conn:
            row = conn.execute(text("""INSERT INTO interop_partners(id,organization_id,name,api_version,base_url,credentials_ref,standard,active,created_by)
                VALUES(:id,:org,:name,:ver,:url,:creds,:std,:active,:actor)
                ON CONFLICT (organization_id, name) DO UPDATE SET
                  api_version=EXCLUDED.api_version, base_url=EXCLUDED.base_url,
                  credentials_ref=EXCLUDED.credentials_ref, standard=EXCLUDED.standard, active=EXCLUDED.active
                RETURNING id,name,api_version,standard,active"""),
                {"id": pid, "org": identity["organization_id"], "name": payload.name, "ver": payload.api_version,
                 "url": payload.base_url, "creds": payload.credentials_ref, "std": payload.standard,
                 "active": payload.active, "actor": identity["account_id"]}).mappings().one()
            audit(conn, identity, "interop.partner.added", pid)
    except IntegrityError as exc:
        conflict(exc)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Outgoing webhooks ───────────────────────────────────────────────────────
@router.get("/webhooks")
def list_webhooks(response: Response, identity=Depends(require_permission("interop:admin"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, event, target_url, active, created_at
            FROM interop_webhooks WHERE organization_id=:org ORDER BY created_at DESC"""),
            {"org": identity["organization_id"]}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/webhooks", status_code=201)
def add_webhook(payload: WebhookData, response: Response,
                identity=Depends(require_permission("interop:admin"))):
    wid = uuid4()
    secret_hash = hashlib.sha256(payload.secret.encode()).hexdigest()
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO interop_webhooks(id,organization_id,event,target_url,secret_hash,active,created_by)
            VALUES(:id,:org,:event,:url,:secret,true,:actor) RETURNING id,event,target_url,active"""),
            {"id": wid, "org": identity["organization_id"], "event": payload.event,
             "url": payload.target_url, "secret": secret_hash, "actor": identity["account_id"]}).mappings().one()
        audit(conn, identity, "interop.webhook.added", wid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


@router.post("/webhooks/{wid}/test", status_code=201)
def test_webhook(wid: UUID, response: Response, identity=Depends(require_permission("interop:admin"))):
    """Record a 'skipped' delivery — no real HTTP until interop_partner_access_enabled is lifted."""
    with tenant_transaction(identity["organization_id"]) as conn:
        wh = conn.execute(text("SELECT event FROM interop_webhooks WHERE id=:wid AND organization_id=:org"),
                          {"wid": wid, "org": identity["organization_id"]}).mappings().one_or_none()
        if wh is None:
            raise HTTPException(404, "Webhook not found")
        payload = {"event": wh["event"], "test": True, "organization_id": str(identity["organization_id"])}
        phash = hashlib.sha256(_json.dumps(payload, sort_keys=True).encode()).hexdigest()
        conn.execute(text("""INSERT INTO interop_webhook_deliveries(id,organization_id,webhook_id,payload_hash,status,attempt)
            VALUES(:id,:org,:wid,:phash,'skipped',0)"""),
            {"id": uuid4(), "org": identity["organization_id"], "wid": wid, "phash": phash})
        audit(conn, identity, "interop.webhook.tested", wid)
    response.headers["Cache-Control"] = "no-store"
    return {"webhook_id": str(wid), "delivery_status": "skipped",
            "reason": "interop_partner_access_enabled is false — no real HTTP delivery"}


# ── DDEX / WIPO standards info (stub — no certification claimed) ────────────
@router.get("/standards")
def standards(response: Response, identity=Depends(require_permission("exchange:read"))):
    response.headers["Cache-Control"] = "no-store"
    return {
        "supported": [
            {"code": "ddex", "name": "DDEX", "status": "mapping_partial",
             "note": "ERN/MEAD mappings not implemented; no certification claimed."},
            {"code": "wipo_connect", "name": "WIPO Connect", "status": "not_connected",
             "note": "Requires authorized access; no connection invented."},
            {"code": "cisac", "name": "CISAC", "status": "mapping_partial",
             "note": "Common Information Schema mapping is partial."},
        ],
        "identifiers": ["ISRC", "ISWC", "IPI", "ISNI"],
        "exports": ["json_v1 (exchange.py)", "csv (interop.py)"],
        "imports": ["json_v1 (exchange.py)", "csv (interop.py)"],
        "certification_claimed": False,
    }
