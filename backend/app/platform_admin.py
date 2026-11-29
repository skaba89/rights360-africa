from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text
from app.auth import current_identity, bearer, digest
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field, StrictBool
from uuid import UUID, uuid4
from sqlalchemy.exc import IntegrityError, ProgrammingError
from app.db import get_engine

router = APIRouter(prefix="/api/v1/platform", tags=["platform administration"])

def require_platform_admin(identity=Depends(current_identity)):
    if identity["role"] != "admin" or not identity.get("mfa_enabled"):
        raise HTTPException(status_code=403, detail="Platform access denied")
    with get_engine().connect() as conn:
        allowed = conn.execute(text("""
            SELECT 1 FROM platform_admins
            WHERE account_id=:account AND organization_id=:org AND active
        """), {"account":identity["account_id"],"org":identity["organization_id"]}).scalar_one_or_none()
    if not allowed:
        raise HTTPException(status_code=403, detail="Platform access denied")
    return identity

@router.get("/me")
def platform_me(response: Response, identity=Depends(require_platform_admin)):
    response.headers["Cache-Control"] = "no-store"
    return {"account_id":identity["account_id"],"organization_id":identity["organization_id"],"platform_role":"super_admin"}

class OrganizationCreate(BaseModel):
    slug: str = Field(min_length=2,max_length=100,pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    name: str = Field(min_length=1,max_length=200)

class OrganizationStatus(BaseModel):
    active: StrictBool

def platform_token(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is None or len(credentials.credentials)>128:
        raise HTTPException(status_code=401,detail="Invalid session")
    return digest(credentials.credentials)

def translate_db_error(exc):
    state = getattr(exc.orig,"sqlstate",None)
    if state == "42501":
        raise HTTPException(status_code=403,detail="Platform access denied") from exc
    if state == "23505":
        raise HTTPException(status_code=409,detail="Organization already exists") from exc
    if state == "23514":
        raise HTTPException(status_code=409,detail="Protected platform organization") from exc
    raise exc

@router.get("/organizations")
def list_organizations(response: Response, limit: int=100, offset: int=0, token=Depends(platform_token), identity=Depends(require_platform_admin)):
    if not 1<=limit<=100 or offset<0:
        raise HTTPException(status_code=422,detail="Invalid pagination")
    try:
        with get_engine().connect() as conn:
            rows = conn.execute(text("SELECT * FROM public.platform_list_organizations(:token,:limit,:offset)"),{"token":token,"limit":limit,"offset":offset}).mappings().all()
    except (IntegrityError,ProgrammingError) as exc:
        translate_db_error(exc)
    response.headers["Cache-Control"]="no-store"
    return [dict(row) for row in rows]

@router.post("/organizations",status_code=201)
def create_organization(payload: OrganizationCreate, token=Depends(platform_token), identity=Depends(require_platform_admin)):
    name=payload.name.strip()
    if not name:
        raise HTTPException(status_code=422,detail="Empty name")
    try:
        with get_engine().begin() as conn:
            org_id=conn.execute(text("SELECT public.platform_create_organization(:token,:id,:slug,:name)"),{"token":token,"id":uuid4(),"slug":payload.slug,"name":name}).scalar_one()
    except (IntegrityError,ProgrammingError) as exc:
        translate_db_error(exc)
    return {"id":org_id,"slug":payload.slug,"name":name,"active":True}

@router.patch("/organizations/{organization_id}/status")
def change_status(organization_id: UUID, payload: OrganizationStatus, token=Depends(platform_token), identity=Depends(require_platform_admin)):
    try:
        with get_engine().begin() as conn:
            found=conn.execute(text("SELECT public.platform_set_organization_active(:token,:id,:active)"),{"token":token,"id":organization_id,"active":payload.active}).scalar_one()
    except (IntegrityError,ProgrammingError) as exc:
        translate_db_error(exc)
    if not found:
        raise HTTPException(status_code=404,detail="Organization not found")
    return {"id":organization_id,"active":payload.active}

from datetime import datetime, timezone, timedelta
from typing import Literal
import json as _json
from app.organization import MODULES
from app.tenant import tenant_transaction

class EntitlementUpdate(BaseModel):
    granted: StrictBool
    expires_at: datetime | None = None

@router.get("/organizations/{organization_id}/entitlements")
def list_entitlements(organization_id: UUID, response: Response, token=Depends(platform_token), identity=Depends(require_platform_admin)):
    try:
        with get_engine().connect() as conn:
            rows=conn.execute(text("SELECT * FROM public.platform_list_entitlements(:token,:org)"),{"token":token,"org":organization_id}).mappings().all()
    except (IntegrityError,ProgrammingError) as exc:
        translate_db_error(exc)
    response.headers["Cache-Control"]="no-store"
    return [dict(row) for row in rows]

@router.put("/organizations/{organization_id}/entitlements/{module_key}")
def set_entitlement(organization_id: UUID,module_key: str,payload: EntitlementUpdate,token=Depends(platform_token),identity=Depends(require_platform_admin)):
    if module_key not in MODULES:
        raise HTTPException(status_code=404,detail="Unknown module")
    expiry=payload.expires_at
    if expiry is not None and (expiry.utcoffset() is None or (payload.granted and expiry<=datetime.now(timezone.utc))):
        raise HTTPException(status_code=422,detail="Invalid expiry")
    try:
        with get_engine().begin() as conn:
            found=conn.execute(text("SELECT public.platform_set_entitlement(:token,:org,:key,:granted,CAST(:expiry AS timestamptz))"),{"token":token,"org":organization_id,"key":module_key,"granted":payload.granted,"expiry":expiry}).scalar_one()
    except (IntegrityError,ProgrammingError) as exc:
        translate_db_error(exc)
    if not found:
        raise HTTPException(status_code=404,detail="Active organization not found")
    return {"module_key":module_key,"granted":payload.granted,"expires_at":expiry}


# ── PHASE 1.2: DSIG-only SaaS catalog + subscription activation ─────────────
# Global plan catalog management + paid subscription activation are DSIG-only
# (require_platform_admin). Institution admins can only READ the catalog + start
# a trialing subscription (commerce.py). The RLS policy on saas_plans (migration
# 0041) blocks institution tenants from writing global catalog rows at the DB
# level — defense in depth on top of this RBAC gate.

class PlanCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    tier: Literal["free", "starter", "pro", "enterprise"]
    price_minor: int = Field(ge=0, default=0)
    currency: str = Field(min_length=3, max_length=3, default="XOF")
    billing_cycle: Literal["monthly", "yearly"] = "monthly"
    module_set: dict = Field(default_factory=dict)
    max_users: int = Field(ge=1, default=5)
    max_works: int = Field(ge=1, default=1000)
    storage_gb: int = Field(ge=1, default=1)


@router.get("/plans")
def platform_list_plans(response: Response, token=Depends(platform_token), identity=Depends(require_platform_admin)):
    """DSIG-only: list all plans (including inactive)."""
    with get_engine().connect() as conn:
        rows = conn.execute(text("""SELECT id, name, tier, price_minor, currency, billing_cycle,
            module_set, max_users, max_works, storage_gb, active
            FROM saas_plans ORDER BY price_minor""")).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [dict(r) for r in rows]


@router.post("/plans", status_code=201)
def platform_create_plan(payload: PlanCreate, response: Response, token=Depends(platform_token), identity=Depends(require_platform_admin)):
    """DSIG-only: create or update a global catalog plan (organization_id=NULL).

    Operates WITHOUT tenant_transaction so app.tenant_id is unset — the saas_plans
    RLS write policy (migration 0041) allows global writes only in this context."""
    pid = uuid4()
    try:
        with get_engine().begin() as conn:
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
    except (IntegrityError, ProgrammingError) as exc:
        translate_db_error(exc)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


class SubscriptionActivate(BaseModel):
    plan_id: UUID
    status: Literal["active", "past_due", "canceled"] = "active"
    period_days: int = Field(ge=1, le=3650, default=30)


@router.post("/organizations/{organization_id}/subscription", status_code=201)
def platform_activate_subscription(organization_id: UUID, payload: SubscriptionActivate, response: Response, token=Depends(platform_token), identity=Depends(require_platform_admin)):
    """DSIG-only: activate (or update) a paid subscription for an institution.

    Institution admins can only self-start trialing subscriptions (commerce.py);
    activating a paid (active) subscription requires this DSIG-only endpoint."""
    period_end = datetime.now(timezone.utc) + timedelta(days=payload.period_days)
    try:
        with tenant_transaction(organization_id) as conn:
            plan = conn.execute(text("SELECT 1 FROM saas_plans WHERE id=:pid AND active=true"),
                                {"pid": payload.plan_id}).scalar_one_or_none()
            if plan is None:
                raise HTTPException(status_code=404, detail="Plan not found")
            row = conn.execute(text("""INSERT INTO saas_subscriptions(id,organization_id,plan_id,status,started_at,current_period_end)
                VALUES(:id,:org,:pid,:status,now(),:pe)
                ON CONFLICT (organization_id) DO UPDATE SET
                  plan_id=EXCLUDED.plan_id, status=EXCLUDED.status, current_period_end=EXCLUDED.current_period_end, canceled_at=NULL
                RETURNING id,plan_id,status,current_period_end"""),
                {"id": uuid4(), "org": organization_id, "pid": payload.plan_id,
                 "status": payload.status, "pe": period_end}).mappings().one()
    except HTTPException:
        raise
    except (IntegrityError, ProgrammingError) as exc:
        translate_db_error(exc)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)
