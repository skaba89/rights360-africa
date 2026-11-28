"""PHASE 13 — Industrialisation OVH.

Adds the backend tracking surfaces for ops/industrialisation: health-check
history + backup-run ledger, exposed via the ops router. The actual ops scripts
(Caddyfile, encrypted backup, supervision/Telegram, release/rollback) + PRA doc
are delivered as files in ``ops/`` + ``docs/``. **"Ne pas modifier les autres
applis DSIG du VPS ; commande exacte + autorisation avant intervention PROD."**

Non-destructive: 2 new tables; no ALTER to existing tables. Roadmap target:
OVH 25 -> 82.

Tables (org-scoped, RLS tenant_scope, ON DELETE CASCADE):
  ops_health_checks    health-check history (component, status, latency_ms)
  ops_backup_runs      backup-run ledger (env, kind, status, size, checksum)
"""
import sqlalchemy as sa
from alembic import op

revision = "0039"
down_revision = "0038"  # PHASE 13 chains after PHASE 12 security
branch_labels = None
depends_on = None

NEW_TABLES = ["ops_health_checks", "ops_backup_runs"]


def _rls(table):
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY tenant_scope ON {table} FOR ALL TO rights360_runtime
    USING (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)""")
    op.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON {table} TO rights360_runtime")


def upgrade():
    # ── 1. Health-check history ─────────────────────────────────────────────
    op.create_table("ops_health_checks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("component", sa.String(30), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("detail", sa.String(500), nullable=False, server_default=""),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("component IN ('database','storage','migration','cache','api') AND status IN ('ok','degraded','down')", name="health_check_valid"))
    op.create_index("ix_health_org_checked", "ops_health_checks", ["organization_id", "checked_at"])

    # ── 2. Backup-run ledger ────────────────────────────────────────────────
    op.create_table("ops_backup_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("env", sa.String(10), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="full"),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("checksum", sa.String(64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("env IN ('dev','rec','prod') AND kind IN ('full','incremental','config') AND status IN ('success','failed','partial','running')", name="backup_run_valid"))

    # ── 3. RLS on the 2 new tables ──────────────────────────────────────────
    for t in NEW_TABLES:
        _rls(t)


def downgrade():
    for t in reversed(NEW_TABLES):
        op.drop_table(t)
