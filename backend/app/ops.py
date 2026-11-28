"""PHASE 13 — Industrialisation OVH router (`/api/v1/ops`).

Ops/industrialisation surfaces: health-check history + live DB ping, platform
supervision metrics stub (CPU/RAM/disk), backup-run ledger, + env config
(ports/compose files). The actual ops scripts (Caddyfile, encrypted backup,
supervision/Telegram, release/rollback) live in ``ops/``; this router exposes
the tracking + read surfaces. **"Ne pas modifier les autres applis DSIG du VPS ;
commande exacte + autorisation avant intervention PROD."**

RBAC: ops:read (admin + manager + auditor), ops:write (admin + manager). The
env config + supervision are read-only informational.
"""
import os
import shutil
from typing import Literal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import text
from app.billing import serialize
from app.exploitation import audit
from app.permissions import require_permission
from app.tenant import tenant_transaction

router = APIRouter(prefix="/api/v1/ops", tags=["ops"])

ENV_PORTS = {"dev": 8500, "rec": 8501, "prod": 8502}


# ── Pydantic payloads ────────────────────────────────────────────────────────
class HealthCheckData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    component: Literal["database", "storage", "migration", "cache", "api"]
    status: Literal["ok", "degraded", "down"]
    detail: str = ""
    latency_ms: int | None = None

    @field_validator("latency_ms")
    @classmethod
    def _lat(cls, v):
        if v is not None and v < 0:
            raise ValueError("latency_ms must be >= 0")
        return v


class BackupRunData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    env: Literal["dev", "rec", "prod"]
    kind: Literal["full", "incremental", "config"] = "full"
    status: Literal["success", "failed", "partial", "running"]
    size_bytes: int | None = None
    duration_seconds: int | None = None
    checksum: str | None = None

    @field_validator("checksum")
    @classmethod
    def _c(cls, v):
        if v is not None and len(v) != 64:
            raise ValueError("checksum must be a 64-hex sha256")
        return v


# ── Health (live DB ping + history) ─────────────────────────────────────────
@router.get("/health")
def health(response: Response, identity=Depends(require_permission("ops:read"))):
    org = identity["organization_id"]
    with tenant_transaction(org) as conn:
        db_ok = True
        latency_ms = 0
        try:
            import time
            t0 = time.perf_counter()
            conn.execute(text("SELECT 1")).scalar_one()
            latency_ms = int((time.perf_counter() - t0) * 1000)
        except Exception:
            db_ok = False
        latest = conn.execute(text("""SELECT DISTINCT ON (component) component, status, detail, latency_ms, checked_at
            FROM ops_health_checks WHERE organization_id=:org ORDER BY component, checked_at DESC"""),
            {"org": org}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return {"database": {"status": "ok" if db_ok else "down", "latency_ms": latency_ms},
            "components": [serialize(r) for r in latest]}


@router.post("/health/check", status_code=201)
def record_health_check(payload: HealthCheckData, response: Response,
                        identity=Depends(require_permission("ops:write"))):
    hcid = uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO ops_health_checks(id,organization_id,component,status,detail,latency_ms)
            VALUES(:id,:org,:component,:status,:detail,:lat) RETURNING id,component,status,checked_at"""),
            {"id": hcid, "org": identity["organization_id"], "component": payload.component,
             "status": payload.status, "detail": payload.detail, "lat": payload.latency_ms}).mappings().one()
        audit(conn, identity, "ops.health.check.recorded", hcid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Supervision (platform metrics stub — no real host access in sandbox) ────
@router.get("/supervision")
def supervision(response: Response, identity=Depends(require_permission("ops:read"))):
    disk = shutil.disk_usage("/")
    import platform
    response.headers["Cache-Control"] = "no-store"
    return {
        "host": platform.node(),
        "cpu_count": os.cpu_count(),
        "disk": {"total_gb": round(disk.total / 1e9, 2), "used_gb": round(disk.used / 1e9, 2),
                 "free_gb": round(disk.free / 1e9, 2), "used_pct": round(disk.used / disk.total * 100, 1)},
        "load_average": os.getloadavg() if hasattr(os, "getloadavg") else None,
        "note": "Stub metrics from the API process host; full supervision via ops/supervision.sh + Telegram.",
    }


# ── Backup ledger ───────────────────────────────────────────────────────────
@router.get("/backups")
def list_backups(response: Response, env: str | None = Query(None, max_length=10),
                 limit: int = Query(50, ge=1, le=200),
                 identity=Depends(require_permission("ops:read"))):
    e = env or ""
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, env, kind, status, size_bytes, duration_seconds, started_at, completed_at
            FROM ops_backup_runs WHERE organization_id=:org
            AND (:e='' OR env=:e) ORDER BY started_at DESC LIMIT :limit"""),
            {"org": identity["organization_id"], "e": e, "limit": limit}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/backups", status_code=201)
def record_backup(payload: BackupRunData, response: Response,
                  identity=Depends(require_permission("ops:write"))):
    bid = uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO ops_backup_runs(id,organization_id,env,kind,status,size_bytes,duration_seconds,checksum,completed_at)
            VALUES(:id,:org,:env,:kind,:status,:size,:dur,:checksum,now()) RETURNING id,env,kind,status,started_at,completed_at"""),
            {"id": bid, "org": identity["organization_id"], "env": payload.env, "kind": payload.kind,
             "status": payload.status, "size": payload.size_bytes, "dur": payload.duration_seconds,
             "checksum": payload.checksum}).mappings().one()
        audit(conn, identity, "ops.backup.recorded", bid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Env config (3 isolated environments, ports already reserved) ───────────
@router.get("/env")
def env_config(response: Response, identity=Depends(require_permission("ops:read"))):
    response.headers["Cache-Control"] = "no-store"
    return {
        "environments": [
            {"name": k, "port": v, "compose_file": f"compose.{'yaml' if k == 'dev' else k + '.yaml'}",
             "isolated": True, "volumes_distinct": True, "secrets_distinct": True}
            for k, v in ENV_PORTS.items()
        ],
        "reverse_proxy": "Caddy (Caddyfile in ops/)",
        "rec_restriction": "VPN/IP allowlist (not publicly exposed)",
        "images_immutable_by_sha": True,
        "production_intervention": "requires explicit authorization + exact command (DSIG policy)",
    }
