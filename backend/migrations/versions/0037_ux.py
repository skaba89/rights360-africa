"""PHASE 11 — UX/UI premium et portails.

Adds the backend surfaces for the UX layer: per-account notifications + user
preferences (language FR/EN, theme light/dark) for i18n + theming persistence,
plus a global search index helper. The frontend enhancements (design system,
sidebar nav, i18n, theme toggle, notifications panel, search box) are delivered
as patches to portal.css / portal.html / portal.js — preserving the existing
SPA routes + API (no TS/React migration, per roadmap).

Non-destructive: 2 new tables; no ALTER to existing tables. Roadmap target:
UX 45 -> 82.

Tables (org-scoped, RLS tenant_scope, ON DELETE CASCADE):
  notifications        per-account notification feed (info/warning/success/error)
  user_preferences     per-account language (fr/en) + theme (light/dark)
"""
import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0036"  # PHASE 11 chains after PHASE 10 interop
branch_labels = None
depends_on = None

NEW_TABLES = ["notifications", "user_preferences"]


def _rls(table):
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY tenant_scope ON {table} FOR ALL TO rights360_runtime
    USING (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)""")
    op.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON {table} TO rights360_runtime")


def upgrade():
    # ── 1. Per-account notifications ────────────────────────────────────────
    op.create_table("notifications",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="info"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.String(1000), nullable=False, server_default=""),
        sa.Column("read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("kind IN ('info','warning','success','error')", name="notif_kind_valid"))
    op.create_index("ix_notif_account_unread", "notifications", ["organization_id", "account_id", "read"])

    # ── 2. User preferences (i18n + theme persistence) ──────────────────────
    op.create_table("user_preferences",
        sa.Column("account_id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("language", sa.String(2), nullable=False, server_default="fr"),
        sa.Column("theme", sa.String(10), nullable=False, server_default="light"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("language IN ('fr','en') AND theme IN ('light','dark')", name="prefs_valid"))

    # ── 3. RLS on the 2 new tables ──────────────────────────────────────────
    for t in NEW_TABLES:
        _rls(t)


def downgrade():
    for t in reversed(NEW_TABLES):
        op.drop_table(t)
