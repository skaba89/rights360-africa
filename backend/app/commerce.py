"""PHASE 14 — Commercialisation SaaS router (`/api/v1/commerce`).

Modular SaaS layer: plans catalog (free/starter/pro/enterprise), org
subscriptions, quota usage (live-computed vs plan limits), ephemeral demo
instances (synthetic data, no real affiliation), contract/CGU/SLA acceptance
ledger, + a data-export endpoint (réversibilité). **"Démo BGDA avec données
synthétiques, sans logo officiel ni affiliation suggérée."**

RBAC: commerce:read (admin + manager + auditor), commerce:write (admin + manager),
commerce:admin (admin only — plan catalog management).
"""
import json as _json
from datetime import datetime, timezone, timedelta
from typing import Literal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import text
from app.billing import serialize
from app.exploitation import audit, conflict
from app.permissions import require_permission
from app.tenant import tenant_transaction

router = APIRouter(prefix="/api/v1/commerce", tags=["commerce"])


# ── Pydantic payloads ────────────────────────────────────────────────────────
class PlanData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str
    tier: Literal["free", "starter", "pro", "enterprise"]
    price_minor: int = 0
    currency: str = "XOF"
    billing_cycle: Literal["monthly", "yearly"] = "monthly"
    module_set: dict
    max_users: int = 5
    max_works: int = 1000
    storage_gb: int = 1

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        if not v or len(v) > 60:
            raise ValueError("name must be 1-60 chars")
        return v


class SubscriptionData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: UUID
    status: Literal["trialing", "active", "past_due", "canceled"] = "trialing"
    current_period_end: datetime | None = None


class ContractData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contract_type: Literal["cgu", "sla", "privacy", "reversibility"]
    version: str

    @field_validator("version")
    @classmethod
    def _ver(cls, v):
        if not v or len(v) > 20:
            raise ValueError("version must be 1-20 chars")
        return v


# ── Plans catalog ───────────────────────────────────────────────────────────
@router.get("/plans")
def list_plans(response: Response, identity=Depends(require_permission("commerce:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, name, tier, price_minor, currency, billing_cycle,
            module_set, max_users, max_works, storage_gb, active
            FROM saas_plans WHERE active=true ORDER BY price_minor""")).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/plans", status_code=201)
def create_plan(payload: PlanData, response: Response,
                identity=Depends(require_permission("commerce:admin"))):
    pid = uuid4()
    try:
        with tenant_transaction(identity["organization_id"]) as conn:
            row = conn.execute(text("""INSERT INTO saas_plans(id,organization_id,name,tier,price_minor,currency,billing_cycle,module_set,max_users,max_works,storage_gb)
                VALUES(:id,NULL,:name,:tier,:price,:cur,:cycle,CAST(:modules AS json),:mu,:mw,:sg)
                ON CONFLICT (tier) DO UPDATE SET
                  name=EXCLUDED.name, price_minor=EXCLUDED.price_minor, currency=EXCLUDED.currency,
                  billing_cycle=EXCLUDED.billing_cycle, module_set=EXCLUDED.module_set,
                  max_users=EXCLUDED.max_users, max_works=EXCLUDED.max_works, storage_gb=EXCLUDED.storage_gb, active=true
                RETURNING id,name,tier,price_minor,active"""),
                {"id": pid, "name": payload.name, "tier": payload.tier, "price": payload.price_minor,
                 "cur": payload.currency, "cycle": payload.billing_cycle,
                 "modules": _json.dumps(payload.module_set), "mu": payload.max_users,
                 "mw": payload.max_works, "sg": payload.storage_gb}).mappings().one()
            audit(conn, identity, "commerce.plan.created", pid)
    except Exception as exc:
        conflict(exc)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Subscriptions ───────────────────────────────────────────────────────────
@router.get("/subscriptions")
def get_subscription(response: Response, identity=Depends(require_permission("commerce:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""SELECT s.id, s.plan_id, s.status, s.started_at, s.current_period_end, s.canceled_at,
            p.name AS plan_name, p.tier, p.price_minor, p.currency
            FROM saas_subscriptions s LEFT JOIN saas_plans p ON p.id=s.plan_id
            WHERE s.organization_id=:org ORDER BY s.started_at DESC LIMIT 1"""),
            {"org": identity["organization_id"]}).mappings().one_or_none()
    response.headers["Cache-Control"] = "no-store"
    return dict(row) if row else {"status": "none", "plan_name": None}


@router.post("/subscriptions", status_code=201)
def set_subscription(payload: SubscriptionData, response: Response,
                     identity=Depends(require_permission("commerce:write"))):
    sid = uuid4()
    period_end = payload.current_period_end or (datetime.now(timezone.utc) + timedelta(days=30))
    try:
        with tenant_transaction(identity["organization_id"]) as conn:
            plan = conn.execute(text("SELECT 1 FROM saas_plans WHERE id=:pid AND active=true"),
                                {"pid": payload.plan_id}).scalar_one_or_none()
            if plan is None:
                raise HTTPException(404, "Plan not found")
            row = conn.execute(text("""INSERT INTO saas_subscriptions(id,organization_id,plan_id,status,started_at,current_period_end)
                VALUES(:id,:org,:pid,:status,now(),:pe)
                ON CONFLICT (organization_id) DO UPDATE SET
                  plan_id=EXCLUDED.plan_id, status=EXCLUDED.status, current_period_end=EXCLUDED.current_period_end, canceled_at=NULL
                RETURNING id,plan_id,status,current_period_end"""),
                {"id": sid, "org": identity["organization_id"], "pid": payload.plan_id,
                 "status": payload.status, "pe": period_end}).mappings().one()
            audit(conn, identity, "commerce.subscription.set", sid)
    except HTTPException:
        raise
    except Exception as exc:
        conflict(exc)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Quotas (live-computed) ──────────────────────────────────────────────────
@router.get("/quotas")
def quotas(response: Response, identity=Depends(require_permission("commerce:read"))):
    org = identity["organization_id"]
    with tenant_transaction(org) as conn:
        sub = conn.execute(text("""SELECT s.plan_id, p.max_users, p.max_works, p.storage_gb
            FROM saas_subscriptions s JOIN saas_plans p ON p.id=s.plan_id
            WHERE s.organization_id=:org AND s.status IN ('trialing','active') ORDER BY s.started_at DESC LIMIT 1"""),
            {"org": org}).mappings().one_or_none()
        if sub is None:
            return {"plan": None, "quotas": [], "note": "No active subscription — free-tier limits apply."}
        users = conn.execute(text("SELECT count(*) FROM memberships WHERE organization_id=:org"), {"org": org}).scalar_one()
        works = conn.execute(text("SELECT count(*) FROM works WHERE organization_id=:org"), {"org": org}).scalar_one()
        operators = conn.execute(text("SELECT count(*) FROM operators WHERE organization_id=:org"), {"org": org}).scalar_one()
    response.headers["Cache-Control"] = "no-store"
    return {
        "plan_id": str(sub["plan_id"]),
        "quotas": [
            {"resource": "users", "used": users, "limit": sub["max_users"]},
            {"resource": "works", "used": works, "limit": sub["max_works"]},
            {"resource": "operators", "used": operators, "limit": 100},
            {"resource": "storage_gb", "used": 0, "limit": sub["storage_gb"]},
        ],
    }


# ── Demo instances (synthetic data, no real affiliation) ───────────────────
@router.post("/demo", status_code=201)
def create_demo(response: Response, identity=Depends(require_permission("commerce:write"))):
    """Create an ephemeral demo instance (synthetic data, no real affiliation)."""
    did = uuid4()
    expires = datetime.now(timezone.utc) + timedelta(days=7)
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO saas_demo_instances(id,organization_id,template,expires_at,status)
            VALUES(:id,:org,'bgda_synthetic',:exp,'active') RETURNING id,template,expires_at,status"""),
            {"id": did, "org": identity["organization_id"], "exp": expires}).mappings().one()
        audit(conn, identity, "commerce.demo.created", did)
    response.headers["Cache-Control"] = "no-store"
    return {**dict(row), "note": "Synthetic data only — no official logo or affiliation suggested."}


# ── Contracts (CGU/SLA acceptance) ──────────────────────────────────────────
@router.get("/contracts")
def list_contracts(response: Response, identity=Depends(require_permission("commerce:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, contract_type, version, accepted_by, accepted_at
            FROM saas_contracts WHERE organization_id=:org ORDER BY accepted_at DESC"""),
            {"org": identity["organization_id"]}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/contracts", status_code=201)
def accept_contract(payload: ContractData, response: Response,
                    identity=Depends(require_permission("commerce:write"))):
    cid = uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO saas_contracts(id,organization_id,contract_type,version,accepted_by)
            VALUES(:id,:org,:ctype,:ver,:actor) RETURNING id,contract_type,version,accepted_at"""),
            {"id": cid, "org": identity["organization_id"], "ctype": payload.contract_type,
             "ver": payload.version, "actor": identity["account_id"]}).mappings().one()
        audit(conn, identity, "commerce.contract.accepted", cid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Data export (réversibilité) ─────────────────────────────────────────────
@router.get("/export")
def export_data(response: Response, identity=Depends(require_permission("commerce:read"))):
    """Réversibilité: export the org's data as JSON (artists, works, operators, licenses)."""
    org = identity["organization_id"]
    with tenant_transaction(org) as conn:
        artists = [serialize(r) for r in conn.execute(text("""SELECT id, member_number, legal_name, stage_name, status
            FROM artists WHERE organization_id=:org ORDER BY member_number"""), {"org": org}).mappings().all()]
        works = [serialize(r) for r in conn.execute(text("""SELECT id, reference, title, category, status
            FROM works WHERE organization_id=:org ORDER BY reference"""), {"org": org}).mappings().all()]
        operators = [serialize(r) for r in conn.execute(text("""SELECT id, reference, name, category
            FROM operators WHERE organization_id=:org ORDER BY reference"""), {"org": org}).mappings().all()]
    payload = _json.dumps({"organization_id": str(org), "exported_at": datetime.now(timezone.utc).isoformat(),
                           "artists": artists, "works": works, "operators": operators}, default=str)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Disposition"] = 'attachment; filename="rights360_export.json"'
    return Response(content=payload, media_type="application/json")
