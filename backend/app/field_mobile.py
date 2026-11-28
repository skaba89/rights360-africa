"""PHASE 7 — Contrôle terrain et mobile router (`/api/v1/field/mobile`).

Enterprise field-operations endpoints layered on the existing field flow
(0023 + field_control.py): missions/tournées, device enrollment, visit
attachments (photos/justificatifs), report signatures, sync-conflict ledger +
resolution. The behavioral hooks (license_status, mission_id, device_id on
submit) live in field_control.py; this router exposes the configuration +
management surfaces.

RBAC: field:read / field:write (existing) + field:mission / field:device /
field:sign / field:resolve (new: the dedicated 'agent' role gets the first
three; conflict resolution is manager+). **No permanent GPS tracking, no full
offline auth until the platform flags are lifted (qualification pending).**
"""
import hashlib
from typing import Literal
from uuid import UUID, uuid4
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from app.billing import serialize
from app.exploitation import audit, conflict
from app.permissions import require_permission
from app.tenant import tenant_transaction
from app import storage

router = APIRouter(prefix="/api/v1/field/mobile", tags=["field-mobile"])
MAX_ATTACHMENT = 10485760  # 10 MB


# ── Pydantic payloads ────────────────────────────────────────────────────────
class MissionData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    agent_id: UUID
    title: str
    planned_date: date | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, v):
        if not v or len(v) > 200:
            raise ValueError("title must be 1-200 chars")
        return v


class MissionStatusData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["planned", "active", "completed", "cancelled"]


class StopData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operator_id: UUID
    sequence: int
    notes: str = ""

    @field_validator("sequence")
    @classmethod
    def _seq(cls, v):
        if v < 1:
            raise ValueError("sequence must be >= 1")
        return v


class StopStatusData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["done", "skipped"]


class DeviceData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    device_label: str
    platform: Literal["android", "ios", "web"]
    fingerprint: str

    @field_validator("device_label")
    @classmethod
    def _label(cls, v):
        if not v or len(v) > 120:
            raise ValueError("device_label must be 1-120 chars")
        return v

    @field_validator("fingerprint")
    @classmethod
    def _fp(cls, v):
        if not v or len(v) > 128:
            raise ValueError("fingerprint must be 1-128 chars")
        return v


class SignatureData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    signature_hash: str

    @field_validator("signature_hash")
    @classmethod
    def _hash(cls, v):
        if len(v) != 64 or not all(c in "0123456789abcdef" for c in v.lower()):
            raise ValueError("signature_hash must be a 64-hex sha256")
        return v.lower()


class ConflictData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conflict_kind: Literal["duplicate", "diverged", "timestamp"]
    server_payload: dict
    client_payload: dict


# ── Missions / tournées ──────────────────────────────────────────────────────
@router.get("/missions")
def list_missions(response: Response, agent_id: UUID | None = Query(None),
                  limit: int = Query(50, ge=1, le=200),
                  identity=Depends(require_permission("field:mission"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT m.id, m.agent_id, m.title, m.status, m.planned_date,
            (SELECT count(*) FROM field_mission_stops s WHERE s.mission_id=m.id) AS stops,
            (SELECT count(*) FROM field_mission_stops s WHERE s.mission_id=m.id AND s.status='done') AS done
            FROM field_missions m WHERE m.organization_id=:org
            AND (:agent IS NULL OR m.agent_id=:agent) ORDER BY m.planned_date DESC NULLS LAST, m.created_at DESC LIMIT :limit"""),
            {"org": identity["organization_id"], "agent": agent_id, "limit": limit}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/missions", status_code=201)
def create_mission(payload: MissionData, response: Response,
                   identity=Depends(require_permission("field:mission"))):
    mid = uuid4()
    try:
        with tenant_transaction(identity["organization_id"]) as conn:
            row = conn.execute(text("""INSERT INTO field_missions(id,organization_id,agent_id,title,status,planned_date,created_by)
                VALUES(:id,:org,:agent,:title,'planned',:pd,:actor) RETURNING id,agent_id,title,status,planned_date"""),
                {"id": mid, "org": identity["organization_id"], "agent": payload.agent_id,
                 "title": payload.title, "pd": payload.planned_date, "actor": identity["account_id"]}).mappings().one()
            audit(conn, identity, "field.mission.created", mid)
    except IntegrityError as exc:
        conflict(exc)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


@router.patch("/missions/{mid}")
def update_mission(mid: UUID, payload: MissionStatusData, response: Response,
                   identity=Depends(require_permission("field:mission"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""UPDATE field_missions SET status=:status
            WHERE id=:mid AND organization_id=:org RETURNING id,status"""),
            {"mid": mid, "org": identity["organization_id"], "status": payload.status}).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Mission not found")
        audit(conn, identity, "field.mission." + payload.status, mid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


@router.get("/missions/{mid}/stops")
def list_stops(mid: UUID, response: Response, identity=Depends(require_permission("field:mission"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, operator_id, sequence, status, notes, completed_at
            FROM field_mission_stops WHERE mission_id=:mid AND organization_id=:org ORDER BY sequence"""),
            {"mid": mid, "org": identity["organization_id"]}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/missions/{mid}/stops", status_code=201)
def add_stop(mid: UUID, payload: StopData, response: Response,
             identity=Depends(require_permission("field:mission"))):
    sid = uuid4()
    try:
        with tenant_transaction(identity["organization_id"]) as conn:
            exists = conn.execute(text("SELECT 1 FROM field_missions WHERE id=:mid AND organization_id=:org"),
                                  {"mid": mid, "org": identity["organization_id"]}).scalar_one_or_none()
            if exists is None:
                raise HTTPException(404, "Mission not found")
            row = conn.execute(text("""INSERT INTO field_mission_stops(id,organization_id,mission_id,operator_id,sequence,status,notes)
                VALUES(:id,:org,:mid,:op,:seq,'pending',:notes) RETURNING id,operator_id,sequence,status"""),
                {"id": sid, "org": identity["organization_id"], "mid": mid, "op": payload.operator_id,
                 "seq": payload.sequence, "notes": payload.notes}).mappings().one()
            audit(conn, identity, "field.stop.added", sid)
    except IntegrityError as exc:
        conflict(exc)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


@router.patch("/missions/{mid}/stops/{sequence}")
def update_stop(mid: UUID, sequence: int, payload: StopStatusData, response: Response,
                identity=Depends(require_permission("field:write"))):
    is_done = payload.status == "done"
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""UPDATE field_mission_stops SET status=:status, completed_at=CASE WHEN :is_done THEN now() ELSE completed_at END
            WHERE mission_id=:mid AND sequence=:seq AND organization_id=:org RETURNING id,status"""),
            {"mid": mid, "seq": sequence, "org": identity["organization_id"],
             "status": payload.status, "is_done": is_done}).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Stop not found")
        audit(conn, identity, "field.stop." + payload.status, row["id"])
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Devices ──────────────────────────────────────────────────────────────────
@router.get("/devices")
def list_devices(response: Response, agent_id: UUID | None = Query(None),
                 identity=Depends(require_permission("field:device"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, agent_id, device_label, platform, enrolled_at, last_seen, revoked, revoked_at
            FROM field_devices WHERE organization_id=:org
            AND (:agent IS NULL OR agent_id=:agent) ORDER BY enrolled_at DESC"""),
            {"org": identity["organization_id"], "agent": agent_id}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/devices", status_code=201)
def enroll_device(payload: DeviceData, response: Response,
                  identity=Depends(require_permission("field:device"))):
    did = uuid4()
    try:
        with tenant_transaction(identity["organization_id"]) as conn:
            row = conn.execute(text("""INSERT INTO field_devices(id,organization_id,agent_id,device_label,platform,fingerprint)
                VALUES(:id,:org,:agent,:label,:platform,:fp)
                ON CONFLICT (organization_id, fingerprint) WHERE revoked=false DO UPDATE SET
                  device_label=EXCLUDED.device_label, platform=EXCLUDED.platform, last_seen=now(), revoked=false, revoked_at=NULL
                RETURNING id, device_label, platform, enrolled_at, last_seen, revoked"""),
                {"id": did, "org": identity["organization_id"], "agent": identity["account_id"],
                 "label": payload.device_label, "platform": payload.platform, "fp": payload.fingerprint}).mappings().one()
            audit(conn, identity, "field.device.enrolled", did)
    except IntegrityError as exc:
        conflict(exc)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


@router.delete("/devices/{did}")
def revoke_device(did: UUID, response: Response, identity=Depends(require_permission("field:device"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""UPDATE field_devices SET revoked=true, revoked_at=now()
            WHERE id=:did AND organization_id=:org AND revoked=false RETURNING id"""),
            {"did": did, "org": identity["organization_id"]}).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Device not found or already revoked")
        audit(conn, identity, "field.device.revoked", did)
    response.headers["Cache-Control"] = "no-store"
    return {"revoked": True}


# ── Visit attachments (photos / justificatifs) ───────────────────────────────
@router.post("/visits/{vid}/attachments", status_code=201)
async def add_attachment(vid: UUID, request: Request, response: Response,
                         kind: Literal["photo", "justificatif"] = Query("photo"),
                         identity=Depends(require_permission("field:write"))):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_ATTACHMENT:
            raise HTTPException(413, "Attachment too large")
        data.extend(chunk)
    if not data:
        raise HTTPException(422, "Empty attachment")
    digest = hashlib.sha256(bytes(data)).hexdigest()
    object_key = f"{identity['organization_id']}/field/{vid}/{digest[:16]}.bin"
    storage.put(object_key, bytes(data), encrypt=False)
    aid = uuid4()
    try:
        with tenant_transaction(identity["organization_id"]) as conn:
            exists = conn.execute(text("SELECT 1 FROM field_visits WHERE id=:vid AND organization_id=:org"),
                                  {"vid": vid, "org": identity["organization_id"]}).scalar_one_or_none()
            if exists is None:
                raise HTTPException(404, "Visit not found")
            row = conn.execute(text("""INSERT INTO field_visit_attachments(id,organization_id,visit_id,kind,sha256,size_bytes,object_key,created_by)
                VALUES(:id,:org,:vid,:kind,:sha,:size,:key,:actor)
                ON CONFLICT (organization_id, visit_id, sha256) DO NOTHING
                RETURNING id,kind,sha256,size_bytes,captured_at"""),
                {"id": aid, "org": identity["organization_id"], "vid": vid, "kind": kind,
                 "sha": digest, "size": len(data), "key": object_key, "actor": identity["account_id"]}).mappings().one_or_none()
            if row is None:
                raise HTTPException(409, "Duplicate attachment")
            audit(conn, identity, "field.attachment." + kind, aid)
    except IntegrityError as exc:
        conflict(exc)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


@router.get("/visits/{vid}/attachments")
def list_attachments(vid: UUID, response: Response, identity=Depends(require_permission("field:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, kind, sha256, size_bytes, captured_at
            FROM field_visit_attachments WHERE visit_id=:vid AND organization_id=:org ORDER BY captured_at"""),
            {"vid": vid, "org": identity["organization_id"]}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


# ── Visit signatures (signed constats) ───────────────────────────────────────
@router.post("/visits/{vid}/signature", status_code=201)
def sign_visit(vid: UUID, payload: SignatureData, response: Response,
               identity=Depends(require_permission("field:sign"))):
    sid = uuid4()
    try:
        with tenant_transaction(identity["organization_id"]) as conn:
            exists = conn.execute(text("SELECT 1 FROM field_visits WHERE id=:vid AND organization_id=:org"),
                                  {"vid": vid, "org": identity["organization_id"]}).scalar_one_or_none()
            if exists is None:
                raise HTTPException(404, "Visit not found")
            row = conn.execute(text("""INSERT INTO field_visit_signatures(id,organization_id,visit_id,signer_id,signer_role,signature_hash)
                VALUES(:id,:org,:vid,:signer,:role,:hash) RETURNING id,signer_role,signed_at"""),
                {"id": sid, "org": identity["organization_id"], "vid": vid,
                 "signer": identity["account_id"], "role": identity["role"], "hash": payload.signature_hash}).mappings().one()
            audit(conn, identity, "field.signed", sid)
    except IntegrityError as exc:
        conflict(exc)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Sync conflicts ───────────────────────────────────────────────────────────
@router.post("/visits/{vid}/conflicts", status_code=201)
def report_conflict(vid: UUID, payload: ConflictData, response: Response,
                    identity=Depends(require_permission("field:write"))):
    cid = uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        exists = conn.execute(text("SELECT 1 FROM field_visits WHERE id=:vid AND organization_id=:org"),
                              {"vid": vid, "org": identity["organization_id"]}).scalar_one_or_none()
        if exists is None:
            raise HTTPException(404, "Visit not found")
        row = conn.execute(text("""INSERT INTO field_sync_conflicts(id,organization_id,visit_id,conflict_kind,server_payload,client_payload)
            VALUES(:id,:org,:vid,:kind,CAST(:server AS jsonb),CAST(:client AS jsonb))
            RETURNING id,conflict_kind,resolved,detected_at"""),
            {"id": cid, "org": identity["organization_id"], "vid": vid, "kind": payload.conflict_kind,
             "server": __import__("json").dumps(payload.server_payload),
             "client": __import__("json").dumps(payload.client_payload)}).mappings().one()
        audit(conn, identity, "field.conflict.reported", cid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


@router.post("/conflicts/{cid}/resolve", status_code=201)
def resolve_conflict(cid: UUID, response: Response, identity=Depends(require_permission("field:resolve"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""UPDATE field_sync_conflicts SET resolved=true, resolved_by=:actor, resolved_at=now()
            WHERE id=:cid AND organization_id=:org AND resolved=false RETURNING id,resolved_at"""),
            {"cid": cid, "org": identity["organization_id"], "actor": identity["account_id"]}).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Conflict not found or already resolved")
        audit(conn, identity, "field.conflict.resolved", cid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


@router.get("/conflicts")
def list_conflicts(response: Response, resolved: bool | None = Query(None),
                   limit: int = Query(50, ge=1, le=200),
                   identity=Depends(require_permission("field:resolve"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, visit_id, conflict_kind, resolved, detected_at, resolved_at
            FROM field_sync_conflicts WHERE organization_id=:org
            AND (:r IS NULL OR resolved=:r) ORDER BY detected_at DESC LIMIT :limit"""),
            {"org": identity["organization_id"], "r": resolved, "limit": limit}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]
