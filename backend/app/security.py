"""PHASE 12 — Cybersécurité et DevSecOps router (`/api/v1/security`).

DevSecOps tracking surfaces: security event log, secrets registry (metadata
only — never the secret values), vulnerability findings feed (SAST/SCA), SBOM,
and an aggregated security posture endpoint. **"Ne pas déclarer invulnérable."**
— the posture endpoint explicitly lists verified controls vs. pending items.

RBAC: security:read (admin + manager + auditor), security:write (admin + manager),
security:admin (admin only — secrets registry). The secrets registry stores
metadata only (key_name, kind, rotation_due, owner) — never the secret values.
"""
import hashlib
from typing import Literal
from uuid import UUID, uuid4
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import text
from app.billing import serialize
from app.exploitation import audit
from app.permissions import require_permission
from app.tenant import tenant_transaction

router = APIRouter(prefix="/api/v1/security", tags=["security"])


# ── Pydantic payloads ────────────────────────────────────────────────────────
class SecurityEventData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    event_kind: str
    severity: Literal["info", "low", "medium", "high", "critical"] = "info"
    detail: str = ""
    actor: UUID | None = None

    @field_validator("event_kind")
    @classmethod
    def _kind(cls, v):
        if not v or len(v) > 40:
            raise ValueError("event_kind must be 1-40 chars")
        return v


class SecretData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key_name: str
    kind: Literal["api_key", "db_password", "signing_key", "oauth_secret", "storage_credentials", "other"]
    rotation_due_at: date | None = None
    last_rotated_at: date | None = None
    owner_role: Literal["admin", "manager"] = "admin"
    notes: str = ""

    @field_validator("key_name")
    @classmethod
    def _name(cls, v):
        if not v or len(v) > 80:
            raise ValueError("key_name must be 1-80 chars")
        return v


class FindingData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    scanner: str
    severity: Literal["info", "low", "medium", "high", "critical"]
    cve: str | None = None
    component: str
    status: Literal["open", "accepted", "resolved", "false_positive"] = "open"

    @field_validator("scanner", "component")
    @classmethod
    def _req(cls, v):
        if not v or len(v) > 120:
            raise ValueError("must be 1-120 chars")
        return v


class SbomData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    component: str
    version: str
    license: str | None = None
    supplier: str | None = None

    @field_validator("component", "version")
    @classmethod
    def _req(cls, v):
        if not v or len(v) > 120:
            raise ValueError("must be 1-120 chars")
        return v


# ── Security events ─────────────────────────────────────────────────────────
@router.get("/events")
def list_events(response: Response, severity: str | None = Query(None, max_length=10),
                limit: int = Query(100, ge=1, le=500),
                identity=Depends(require_permission("security:read"))):
    sev = severity or ""
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, event_kind, severity, detail, actor, created_at
            FROM security_events WHERE organization_id=:org
            AND (:sev='' OR severity=:sev) ORDER BY created_at DESC LIMIT :limit"""),
            {"org": identity["organization_id"], "sev": sev, "limit": limit}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/events", status_code=201)
def create_event(payload: SecurityEventData, request: Request, response: Response,
                 identity=Depends(require_permission("security:write"))):
    ip_hash = None
    if request.client and request.client.host:
        ip_hash = hashlib.sha256(request.client.host.encode()).hexdigest()[:64]
    eid = uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO security_events(id,organization_id,event_kind,severity,detail,actor,ip_hash)
            VALUES(:id,:org,:kind,:sev,:detail,:actor,:ip) RETURNING id,event_kind,severity,created_at"""),
            {"id": eid, "org": identity["organization_id"], "kind": payload.event_kind, "sev": payload.severity,
             "detail": payload.detail, "actor": payload.actor, "ip": ip_hash}).mappings().one()
        audit(conn, identity, "security.event.recorded", eid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Secrets registry (metadata only) ────────────────────────────────────────
@router.get("/secrets")
def list_secrets(response: Response, identity=Depends(require_permission("security:admin"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, key_name, kind, rotation_due_at, last_rotated_at, owner_role, notes
            FROM secrets_registry WHERE organization_id=:org ORDER BY key_name"""),
            {"org": identity["organization_id"]}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/secrets", status_code=201)
def add_secret(payload: SecretData, response: Response,
               identity=Depends(require_permission("security:admin"))):
    sid = uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO secrets_registry(id,organization_id,key_name,kind,rotation_due_at,last_rotated_at,owner_role,notes)
            VALUES(:id,:org,:name,:kind,:rd,:lr,:owner,:notes)
            ON CONFLICT (organization_id, key_name) DO UPDATE SET
              kind=EXCLUDED.kind, rotation_due_at=EXCLUDED.rotation_due_at,
              last_rotated_at=EXCLUDED.last_rotated_at, owner_role=EXCLUDED.owner_role, notes=EXCLUDED.notes
            RETURNING id,key_name,kind,rotation_due_at"""),
            {"id": sid, "org": identity["organization_id"], "name": payload.key_name, "kind": payload.kind,
             "rd": payload.rotation_due_at, "lr": payload.last_rotated_at, "owner": payload.owner_role,
             "notes": payload.notes}).mappings().one()
        audit(conn, identity, "security.secret.registered", sid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Vulnerability findings ──────────────────────────────────────────────────
@router.get("/findings")
def list_findings(response: Response, status: str | None = Query(None, max_length=20),
                  limit: int = Query(100, ge=1, le=500),
                  identity=Depends(require_permission("security:read"))):
    st = status or ""
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, scanner, severity, cve, component, status, detected_at, resolved_at
            FROM vulnerability_findings WHERE organization_id=:org
            AND (:st='' OR status=:st) ORDER BY detected_at DESC LIMIT :limit"""),
            {"org": identity["organization_id"], "st": st, "limit": limit}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/findings", status_code=201)
def add_finding(payload: FindingData, response: Response,
                identity=Depends(require_permission("security:write"))):
    fid = uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO vulnerability_findings(id,organization_id,scanner,severity,cve,component,status)
            VALUES(:id,:org,:scanner,:sev,:cve,:component,:status) RETURNING id,scanner,severity,component,status,detected_at"""),
            {"id": fid, "org": identity["organization_id"], "scanner": payload.scanner, "sev": payload.severity,
             "cve": payload.cve, "component": payload.component, "status": payload.status}).mappings().one()
        audit(conn, identity, "security.finding.recorded", fid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


@router.post("/findings/{fid}/resolve", status_code=201)
def resolve_finding(fid: UUID, response: Response, identity=Depends(require_permission("security:write"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""UPDATE vulnerability_findings SET status='resolved', resolved_at=now()
            WHERE id=:fid AND organization_id=:org AND status IN ('open','accepted') RETURNING id,status,resolved_at"""),
            {"fid": fid, "org": identity["organization_id"]}).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Finding not found or already resolved")
        audit(conn, identity, "security.finding.resolved", fid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── SBOM ────────────────────────────────────────────────────────────────────
@router.get("/sbom")
def list_sbom(response: Response, identity=Depends(require_permission("security:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, component, version, license, supplier, added_at
            FROM sbom_components WHERE organization_id=:org ORDER BY component LIMIT 500"""),
            {"org": identity["organization_id"]}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/sbom", status_code=201)
def add_sbom(payload: SbomData, response: Response,
             identity=Depends(require_permission("security:write"))):
    bid = uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO sbom_components(id,organization_id,component,version,license,supplier)
            VALUES(:id,:org,:component,:version,:license,:supplier)
            ON CONFLICT (organization_id, component, version) DO UPDATE SET
              license=EXCLUDED.license, supplier=EXCLUDED.supplier
            RETURNING id,component,version,license,supplier"""),
            {"id": bid, "org": identity["organization_id"], "component": payload.component,
             "version": payload.version, "license": payload.license, "supplier": payload.supplier}).mappings().one()
        audit(conn, identity, "security.sbom.added", bid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Aggregated posture (explicitly NOT "invulnerable") ─────────────────────
@router.get("/posture")
def posture(response: Response, identity=Depends(require_permission("security:read"))):
    org = identity["organization_id"]
    with tenant_transaction(org) as conn:
        open_findings = conn.execute(text("""SELECT count(*) FILTER (WHERE severity IN ('high','critical') AND status='open') AS high_open,
            count(*) FILTER (WHERE status='open') AS total_open FROM vulnerability_findings WHERE organization_id=:org"""),
            {"org": org}).mappings().one()
        secrets_overdue = conn.execute(text("""SELECT count(*) FROM secrets_registry
            WHERE organization_id=:org AND rotation_due_at IS NOT NULL AND rotation_due_at < CURRENT_DATE"""),
            {"org": org}).scalar_one()
        sbom_count = conn.execute(text("SELECT count(*) FROM sbom_components WHERE organization_id=:org"),
                                  {"org": org}).scalar_one()
        recent_events = conn.execute(text("""SELECT count(*) FROM security_events
            WHERE organization_id=:org AND created_at > now() - interval '24 hours'"""),
            {"org": org}).scalar_one()
    response.headers["Cache-Control"] = "no-store"
    return {
        "findings": {"high_critical_open": open_findings["high_open"], "total_open": open_findings["total_open"]},
        "secrets_overdue_rotation": secrets_overdue,
        "sbom_components": sbom_count,
        "security_events_24h": recent_events,
        "verified_controls": ["argon2_password_hashing", "totp_mfa_anti_replay", "rate_limiting",
                              "rls_tenant_isolation", "csp_strict_portal", "audit_events"],
        "pending": ["sast_automation", "sca_dependency_scan", "image_scan", "penetration_test",
                    "hmac_webhook_signing", "automated_secret_rotation"],
        "declared_invulnerable": False,
    }
