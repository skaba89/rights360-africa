"""PHASE 9 — Data warehouse et BI router (`/api/v1/dw`).

Lightweight dimensional DW on top of the transactional schema: idempotent ETL
pipelines (refresh_dimensions / refresh_facts / refresh_kpis), dimension + fact
reads, KPI snapshots for executive dashboards with period comparison, data
catalog, and CSV export. **"Éviter une infra disproportionnée"** — same Postgres,
``dw_*`` tables, RLS-isolated per tenant, manual-trigger ETL (no auto-refresh
until the ``dw_auto_refresh_enabled`` flag is lifted).

RBAC: dw:read (admin + manager + auditor), dw:run (admin + manager). The ETL is
idempotent: each run computes a checksum of its source tables; if the last
successful run has the same checksum, the run is recorded as 'skipped' (no
duplicate history rows).
"""
import csv
import io
from typing import Literal
from uuid import UUID, uuid4
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import text
from app.billing import serialize
from app.exploitation import audit
from app.permissions import require_permission
from app.tenant import tenant_transaction

router = APIRouter(prefix="/api/v1/dw", tags=["data-warehouse"])

PIPELINES = ("refresh_dimensions", "refresh_facts", "refresh_kpis")


# ── Pydantic payloads ────────────────────────────────────────────────────────
class CatalogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    table_name: str
    kind: Literal["dimension", "fact", "kpi", "catalog", "pipeline"]
    description: str = ""
    owner_role: Literal["admin", "manager", "auditor"] = "admin"
    sensitivity: Literal["public", "internal", "confidential", "restricted"] = "internal"

    @field_validator("table_name")
    @classmethod
    def _t(cls, v):
        if not v or len(v) > 80:
            raise ValueError("table_name must be 1-80 chars")
        return v


# ── Checksum helpers (idempotence) ───────────────────────────────────────────
def _checksum(conn, org, sources):
    # count-based idempotence (robust to source tables without a created_at column).
    parts = []
    for table in sources:
        parts.append(conn.execute(text(
            f"SELECT count(*)::text FROM {table} WHERE organization_id=:org"
        ), {"org": org}).scalar())
    import hashlib
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:64]


def _last_run(conn, org, pipeline):
    return conn.execute(text("""SELECT checksum, status FROM dw_pipeline_runs
        WHERE organization_id=:org AND pipeline_name=:p
        ORDER BY started_at DESC, id DESC LIMIT 1"""),
        {"org": org, "p": pipeline}).mappings().one_or_none()


# ── ETL: dimensions (SCD-style snapshot) ─────────────────────────────────────
def _refresh_dimensions(conn, org):
    rows = 0
    # Expire current versions, then insert a fresh snapshot (history kept via valid_to).
    for dim, src, cols in [
        ("dw_dim_artist", "artists", "id,member_number,legal_name,status"),
        ("dw_dim_work", "works", "id,reference,title,category,status"),
        ("dw_dim_operator", "operators", "id,reference,name,category"),
    ]:
        conn.execute(text(f"UPDATE {dim} SET valid_to=now() WHERE organization_id=:org AND valid_to IS NULL"), {"org": org})
        col_list = cols.split(",")
        insert_cols = ",".join(["id", "organization_id", col_list[0].split(",")[0].replace("id", "artist_id" if dim=="dw_dim_artist" else "work_id" if dim=="dw_dim_work" else "operator_id")] + col_list[1:])
        # Build INSERT...SELECT with gen_random_uuid()
        src_cols = cols
        dim_cols = {"dw_dim_artist": "artist_id,member_number,legal_name,status",
                    "dw_dim_work": "work_id,reference,title,category,status",
                    "dw_dim_operator": "operator_id,reference,name,category"}[dim]
        n = conn.execute(text(f"""INSERT INTO {dim}(id,organization_id,{dim_cols})
            SELECT gen_random_uuid(), :org, {src_cols} FROM {src} WHERE organization_id=:org"""),
            {"org": org}).rowcount
        rows += n
    return rows


def _refresh_facts(conn, org):
    rows = 0
    # Broadcast facts from media_observations (dedup by observation_id).
    n = conn.execute(text("""INSERT INTO dw_fact_broadcast(id,organization_id,observation_id,operator_id,aired_at,duration_seconds)
        SELECT gen_random_uuid(), :org, id, operator_id, aired_at, duration_seconds FROM media_observations WHERE organization_id=:org
        ON CONFLICT (organization_id, observation_id) DO NOTHING"""), {"org": org}).rowcount
    rows += n
    # Invoice facts from royalty_invoices (dedup by invoice_id).
    n = conn.execute(text("""INSERT INTO dw_fact_invoice(id,organization_id,invoice_id,license_id,usage_date,amount_minor,currency)
        SELECT gen_random_uuid(), :org, id, license_id, usage_date, amount_minor, currency FROM royalty_invoices WHERE organization_id=:org
        ON CONFLICT (organization_id, invoice_id) DO NOTHING"""), {"org": org}).rowcount
    rows += n
    # Distribution facts from royalty_distributions (dedup by distribution_id).
    n = conn.execute(text("""INSERT INTO dw_fact_distribution(id,organization_id,distribution_id,declaration_id,gross_minor,commission_minor,net_minor,currency)
        SELECT gen_random_uuid(), :org, id, declaration_id, gross_minor, commission_minor, net_minor, currency FROM royalty_distributions WHERE organization_id=:org
        ON CONFLICT (organization_id, distribution_id) DO NOTHING"""), {"org": org}).rowcount
    rows += n
    return rows


def _refresh_kpis(conn, org, run_id):
    kpis = []
    kpis.append(("broadcasts_count", conn.execute(text(
        "SELECT count(*) FROM dw_fact_broadcast WHERE organization_id=:org"), {"org": org}).scalar(), "all"))
    kpis.append(("invoices_count", conn.execute(text(
        "SELECT count(*) FROM dw_fact_invoice WHERE organization_id=:org"), {"org": org}).scalar(), "all"))
    kpis.append(("invoiced_minor_total", conn.execute(text(
        "SELECT COALESCE(sum(amount_minor),0) FROM dw_fact_invoice WHERE organization_id=:org"), {"org": org}).scalar(), "all"))
    kpis.append(("distributed_net_minor_total", conn.execute(text(
        "SELECT COALESCE(sum(net_minor),0) FROM dw_fact_distribution WHERE organization_id=:org"), {"org": org}).scalar(), "all"))
    kpis.append(("operators_active", conn.execute(text(
        "SELECT count(*) FROM dw_dim_operator WHERE organization_id=:org AND valid_to IS NULL"), {"org": org}).scalar(), "all"))
    kpis.append(("works_registered", conn.execute(text(
        "SELECT count(*) FROM dw_dim_work WHERE organization_id=:org AND status='registered' AND valid_to IS NULL"), {"org": org}).scalar(), "all"))
    now = datetime.now(timezone.utc).strftime("%Y-%m")
    for name, val, period in kpis:
        conn.execute(text("""INSERT INTO dw_kpi_snapshots(id,organization_id,kpi_name,value_numeric,period,pipeline_run_id)
            VALUES(:id,:org,:name,:val,:period,:run)"""),
            {"id": uuid4(), "org": org, "name": name, "val": val, "period": now, "run": run_id})
    return len(kpis)


# ── Pipeline run (idempotent ETL) ────────────────────────────────────────────
@router.post("/pipelines/{name}/run", status_code=201)
def run_pipeline(name: str, response: Response, identity=Depends(require_permission("dw:run"))):
    if name not in PIPELINES:
        raise HTTPException(404, f"Unknown pipeline (available: {', '.join(PIPELINES)})")
    org = identity["organization_id"]
    sources = {"refresh_dimensions": ("artists", "works", "operators"),
               "refresh_facts": ("media_observations", "royalty_invoices", "royalty_distributions"),
               "refresh_kpis": ("dw_fact_broadcast", "dw_fact_invoice", "dw_fact_distribution")}[name]
    run_id = uuid4()
    with tenant_transaction(org) as conn:
        checksum = _checksum(conn, org, sources)
        last = _last_run(conn, org, name)
        if last and last["checksum"] == checksum and last["status"] == "completed":
            conn.execute(text("""INSERT INTO dw_pipeline_runs(id,organization_id,pipeline_name,status,rows_processed,checksum,triggered_by)
                VALUES(:id,:org,:p,'skipped',0,:checksum,:actor)"""),
                {"id": run_id, "org": org, "p": name, "checksum": checksum, "actor": identity["account_id"]})
            audit(conn, identity, f"dw.pipeline.{name}.skipped", run_id)
            response.headers["Cache-Control"] = "no-store"
            return {"run_id": str(run_id), "pipeline": name, "status": "skipped", "rows_processed": 0}
        conn.execute(text("""INSERT INTO dw_pipeline_runs(id,organization_id,pipeline_name,status,rows_processed,checksum,triggered_by)
            VALUES(:id,:org,:p,'running',0,:checksum,:actor)"""),
            {"id": run_id, "org": org, "p": name, "checksum": checksum, "actor": identity["account_id"]})
        try:
            if name == "refresh_dimensions":
                rows = _refresh_dimensions(conn, org)
            elif name == "refresh_facts":
                rows = _refresh_facts(conn, org)
            else:
                rows = _refresh_kpis(conn, org, run_id)
            conn.execute(text("""UPDATE dw_pipeline_runs SET status='completed', completed_at=now(), rows_processed=:rows WHERE id=:id"""),
                         {"id": run_id, "rows": rows})
            audit(conn, identity, f"dw.pipeline.{name}.completed", run_id)
        except Exception as exc:
            conn.execute(text("""UPDATE dw_pipeline_runs SET status='failed', completed_at=now() WHERE id=:id"""), {"id": run_id})
            raise HTTPException(500, f"Pipeline failed: {exc}") from exc
    response.headers["Cache-Control"] = "no-store"
    return {"run_id": str(run_id), "pipeline": name, "status": "completed", "rows_processed": rows}


@router.get("/pipelines/runs")
def pipeline_runs(response: Response, pipeline: str | None = Query(None, max_length=60),
                  limit: int = Query(50, ge=1, le=200),
                  identity=Depends(require_permission("dw:read"))):
    p_filter = pipeline or ""
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, pipeline_name, status, started_at, completed_at, rows_processed
            FROM dw_pipeline_runs WHERE organization_id=:org
            AND (:p='' OR pipeline_name=:p) ORDER BY started_at DESC, id DESC LIMIT :limit"""),
            {"org": identity["organization_id"], "p": p_filter, "limit": limit}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


# ── Dimensions / facts reads ─────────────────────────────────────────────────
@router.get("/dimensions/{name}")
def list_dimension(name: str, response: Response, limit: int = Query(100, ge=1, le=1000),
                   identity=Depends(require_permission("dw:read"))):
    dims = {"artist": ("dw_dim_artist", "artist_id,member_number,legal_name,status,valid_from,valid_to"),
            "work": ("dw_dim_work", "work_id,reference,title,category,status,valid_from,valid_to"),
            "operator": ("dw_dim_operator", "operator_id,reference,name,category,valid_from,valid_to"),
            "period": ("dw_dim_period", "date_value,year,quarter,month,week")}
    if name not in dims:
        raise HTTPException(404, f"Unknown dimension (available: {', '.join(dims)})")
    table, cols = dims[name]
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text(f"SELECT {cols} FROM {table} WHERE organization_id=:org AND valid_to IS NULL ORDER BY 1 LIMIT :limit"),
                            {"org": identity["organization_id"], "limit": limit}).mappings().all() if name != "period" else \
               conn.execute(text(f"SELECT {cols} FROM {table} WHERE organization_id=:org ORDER BY date_value LIMIT :limit"),
                            {"org": identity["organization_id"], "limit": limit}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.get("/facts/{name}")
def list_fact(name: str, response: Response, limit: int = Query(100, ge=1, le=1000),
              identity=Depends(require_permission("dw:read"))):
    facts = {"broadcast": ("dw_fact_broadcast", "observation_id,operator_id,aired_at,duration_seconds"),
             "invoice": ("dw_fact_invoice", "invoice_id,license_id,usage_date,amount_minor,currency"),
             "distribution": ("dw_fact_distribution", "distribution_id,declaration_id,gross_minor,commission_minor,net_minor,currency")}
    if name not in facts:
        raise HTTPException(404, f"Unknown fact (available: {', '.join(facts)})")
    table, cols = facts[name]
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text(f"SELECT {cols} FROM {table} WHERE organization_id=:org ORDER BY 1 LIMIT :limit"),
                            {"org": identity["organization_id"], "limit": limit}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


# ── KPIs + dashboard ────────────────────────────────────────────────────────
@router.get("/kpis")
def kpis(response: Response, identity=Depends(require_permission("dw:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT DISTINCT ON (kpi_name) kpi_name, value_numeric, value_text, period, snapshot_at
            FROM dw_kpi_snapshots WHERE organization_id=:org ORDER BY kpi_name, snapshot_at DESC"""),
            {"org": identity["organization_id"]}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.get("/dashboard")
def dashboard(response: Response, identity=Depends(require_permission("dw:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        org = identity["organization_id"]
        kpis = {r["kpi_name"]: r["value_numeric"] for r in conn.execute(text(
            """SELECT DISTINCT ON (kpi_name) kpi_name, value_numeric FROM dw_kpi_snapshots
               WHERE organization_id=:org ORDER BY kpi_name, snapshot_at DESC"""), {"org": org}).mappings().all()}
        last_run = conn.execute(text("""SELECT pipeline_name, status, completed_at FROM dw_pipeline_runs
            WHERE organization_id=:org ORDER BY started_at DESC, id DESC LIMIT 5"""), {"org": org}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return {"kpis": kpis, "recent_runs": [serialize(r) for r in last_run]}


# ── Data catalog ────────────────────────────────────────────────────────────
@router.get("/catalog")
def list_catalog(response: Response, identity=Depends(require_permission("dw:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT table_name, kind, description, owner_role, sensitivity, last_updated
            FROM dw_data_catalog WHERE organization_id=:org ORDER BY table_name"""),
            {"org": identity["organization_id"]}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/catalog", status_code=201)
def add_catalog_entry(payload: CatalogEntry, response: Response,
                      identity=Depends(require_permission("dw:run"))):
    eid = uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO dw_data_catalog(id,organization_id,table_name,kind,description,owner_role,sensitivity)
            VALUES(:id,:org,:t,:kind,:desc,:owner,:sens)
            ON CONFLICT (organization_id, table_name) DO UPDATE SET
              kind=EXCLUDED.kind, description=EXCLUDED.description, owner_role=EXCLUDED.owner_role,
              sensitivity=EXCLUDED.sensitivity, last_updated=now()
            RETURNING table_name,kind,owner_role,sensitivity"""),
            {"id": eid, "org": identity["organization_id"], "t": payload.table_name, "kind": payload.kind,
             "desc": payload.description, "owner": payload.owner_role, "sens": payload.sensitivity}).mappings().one()
        audit(conn, identity, "dw.catalog.added", eid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── CSV export (stub for PDF/Excel — Phase 11 UX) ───────────────────────────
@router.get("/export")
def export(fact: Literal["broadcast", "invoice", "distribution"] = Query("invoice"),
           identity=Depends(require_permission("dw:read"))):
    facts = {"broadcast": ("dw_fact_broadcast", ["observation_id", "operator_id", "aired_at", "duration_seconds"]),
             "invoice": ("dw_fact_invoice", ["invoice_id", "license_id", "usage_date", "amount_minor", "currency"]),
             "distribution": ("dw_fact_distribution", ["distribution_id", "declaration_id", "gross_minor", "commission_minor", "net_minor", "currency"])}
    table, cols = facts[fact]
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text(f"SELECT {','.join(cols)} FROM {table} WHERE organization_id=:org ORDER BY 1 LIMIT 5000"),
                            {"org": identity["organization_id"]}).mappings().all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(cols)
    for r in rows:
        writer.writerow([r[c] for c in cols])
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="dw_fact_{fact}.csv"',
                             "Cache-Control": "no-store"})
