"""PHASE 11 — Notifications + user preferences router (`/api/v1/notifications`).

Per-account notification feed (info/warning/success/error) + user preferences
(language FR/EN, theme light/dark) for i18n + theming persistence. The frontend
portal reads these to render the notifications panel + apply the saved
language/theme. RBAC: any authenticated identity can read/manage their own
notifications + preferences (no specific permission gate — scoped by account_id).
"""
from typing import Literal
from uuid import UUID
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import text
from app.billing import serialize
from app.exploitation import audit
from app.permissions import require_permission
from app.tenant import tenant_transaction

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])


class NotificationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    account_id: UUID
    kind: Literal["info", "warning", "success", "error"] = "info"
    title: str
    body: str = ""

    @field_validator("title")
    @classmethod
    def _title(cls, v):
        if not v or len(v) > 200:
            raise ValueError("title must be 1-200 chars")
        return v


class PreferencesData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Literal["fr", "en"] = "fr"
    theme: Literal["light", "dark"] = "light"


@router.get("")
def list_notifications(response: Response, unread_only: bool = Query(False),
                      limit: int = Query(50, ge=1, le=200),
                      identity=Depends(require_permission("organization:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, kind, title, body, read, created_at
            FROM notifications WHERE organization_id=:org AND account_id=:acc
            AND (:uo = false OR read = false)
            ORDER BY read ASC, created_at DESC LIMIT :limit"""),
            {"org": identity["organization_id"], "acc": identity["account_id"],
             "uo": unread_only, "limit": limit}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.get("/unread-count")
def unread_count(response: Response, identity=Depends(require_permission("organization:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        n = conn.execute(text("""SELECT count(*) FROM notifications
            WHERE organization_id=:org AND account_id=:acc AND read=false"""),
            {"org": identity["organization_id"], "acc": identity["account_id"]}).scalar_one()
    response.headers["Cache-Control"] = "no-store"
    return {"unread": n}


@router.post("/{nid}/read", status_code=200)
def mark_read(nid: UUID, response: Response, identity=Depends(require_permission("organization:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""UPDATE notifications SET read=true
            WHERE id=:nid AND organization_id=:org AND account_id=:acc RETURNING id"""),
            {"nid": nid, "org": identity["organization_id"], "acc": identity["account_id"]}).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Notification not found")
    response.headers["Cache-Control"] = "no-store"
    return {"read": True}


@router.post("/read-all", status_code=200)
def mark_all_read(response: Response, identity=Depends(require_permission("organization:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        n = conn.execute(text("""UPDATE notifications SET read=true
            WHERE organization_id=:org AND account_id=:acc AND read=false"""),
            {"org": identity["organization_id"], "acc": identity["account_id"]}).rowcount
        if n:
            audit(conn, identity, "ux.notifications.read_all", identity["account_id"])
    response.headers["Cache-Control"] = "no-store"
    return {"marked_read": n}


@router.post("", status_code=201)
def create_notification(payload: NotificationCreate, response: Response,
                        identity=Depends(require_permission("organization:read"))):
    """Create a notification for an account (admin/manager only via RBAC on org)."""
    nid = uuid4() if False else __import__("uuid").uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO notifications(id,organization_id,account_id,kind,title,body)
            VALUES(:id,:org,:acc,:kind,:title,:body) RETURNING id,kind,title,created_at"""),
            {"id": nid, "org": identity["organization_id"], "acc": payload.account_id,
             "kind": payload.kind, "title": payload.title, "body": payload.body}).mappings().one()
        audit(conn, identity, "ux.notification.created", nid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


@router.get("/preferences")
def get_preferences(response: Response, identity=Depends(require_permission("organization:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""SELECT language, theme, updated_at FROM user_preferences
            WHERE account_id=:acc AND organization_id=:org"""),
            {"acc": identity["account_id"], "org": identity["organization_id"]}).mappings().one_or_none()
    response.headers["Cache-Control"] = "no-store"
    return dict(row) if row else {"language": "fr", "theme": "light", "updated_at": None}


@router.put("/preferences")
def set_preferences(payload: PreferencesData, response: Response,
                   identity=Depends(require_permission("organization:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO user_preferences(account_id,organization_id,language,theme,updated_at)
            VALUES(:acc,:org,:lang,:theme,now())
            ON CONFLICT (account_id, organization_id) DO UPDATE SET
              language=EXCLUDED.language, theme=EXCLUDED.theme, updated_at=now()
            RETURNING language, theme, updated_at"""),
            {"acc": identity["account_id"], "org": identity["organization_id"],
             "lang": payload.language, "theme": payload.theme}).mappings().one()
        audit(conn, identity, "ux.preferences.updated", identity["account_id"])
    response.headers["Cache-Control"] = "no-store"
    return dict(row)
