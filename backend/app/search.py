"""PHASE 11 — Global search router (`/api/v1/search`).

Unified search across artists, works, and operators (by name / title /
reference / member_number) for the portal's global search box. Tenant-isolated
via RLS. RBAC: any authenticated identity (organization:read).
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import text
from app.billing import serialize
from app.permissions import require_permission
from app.tenant import tenant_transaction

router = APIRouter(prefix="/api/v1/search", tags=["search"])


@router.get("")
def search(response: Response, q: str = Query(..., min_length=1, max_length=200),
           kind: str = Query("all", max_length=20),
           limit: int = Query(20, ge=1, le=100),
           identity=Depends(require_permission("organization:read"))):
    if kind not in ("all", "artists", "works", "operators"):
        raise HTTPException(422, "kind must be one of: all, artists, works, operators")
    org = identity["organization_id"]
    pattern = f"%{q}%"
    results = {"artists": [], "works": [], "operators": []}
    with tenant_transaction(org) as conn:
        if kind in ("all", "artists"):
            results["artists"] = [serialize(r) for r in conn.execute(text("""
                SELECT id, member_number, legal_name, COALESCE(stage_name,'') AS stage_name, status
                FROM artists WHERE organization_id=:org
                AND (lower(legal_name) LIKE lower(:p) OR lower(member_number) LIKE lower(:p)
                     OR lower(COALESCE(stage_name,'')) LIKE lower(:p))
                ORDER BY legal_name LIMIT :l"""),
                {"org": org, "p": pattern, "l": limit}).mappings().all()]
        if kind in ("all", "works"):
            results["works"] = [serialize(r) for r in conn.execute(text("""
                SELECT id, reference, title, category, status
                FROM works WHERE organization_id=:org
                AND (lower(title) LIKE lower(:p) OR lower(reference) LIKE lower(:p))
                ORDER BY title LIMIT :l"""),
                {"org": org, "p": pattern, "l": limit}).mappings().all()]
        if kind in ("all", "operators"):
            results["operators"] = [serialize(r) for r in conn.execute(text("""
                SELECT id, reference, name, category
                FROM operators WHERE organization_id=:org
                AND (lower(name) LIKE lower(:p) OR lower(reference) LIKE lower(:p))
                ORDER BY name LIMIT :l"""),
                {"org": org, "p": pattern, "l": limit}).mappings().all()]
    response.headers["Cache-Control"] = "no-store"
    return {"query": q, "results": results, "total": sum(len(v) for v in results.values())}
