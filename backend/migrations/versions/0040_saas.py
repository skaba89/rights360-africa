"""PHASE 14 — Commercialisation SaaS.

Adds the SaaS commercialisation layer: modular plans (free/starter/pro/
enterprise), subscriptions, quota usage tracking, ephemeral demo instances,
contract/CGU/SLA acceptance, + a data-export endpoint (réversibilité). Builds on
the existing entitlements (`module_entitlements`) + invitations. **"Démo BGDA
avec données synthétiques, sans logo officiel ni affiliation suggérée."**

Non-destructive: 5 new tables; no ALTER to existing tables. Roadmap target:
Commercialisation 15 -> 70.

Tables (all org-scoped where applicable, RLS tenant_scope, ON DELETE CASCADE):
  saas_plans              modular offers (tier, price, modules, quotas)
  saas_subscriptions      org subscription (status, period, plan_id)
  saas_quota_usage        per-org resource usage vs plan limits
  saas_demo_instances     ephemeral demo orgs (template, expires_at)
  saas_contracts          CGU/SLA acceptance ledger (version, accepted_at)
"""
import sqlalchemy as sa
from alembic import op

revision = "0040"
down_revision = "0039"  # PHASE 14 chains after PHASE 13 ovh
branch_labels = None
depends_on = None

ORG_TABLES = ["saas_subscriptions", "saas_quota_usage", "saas_contracts"]
NEW_TABLES = ["saas_plans"] + ORG_TABLES + ["saas_demo_instances"]


def _rls(table):
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY tenant_scope ON {table} FOR ALL TO rights360_runtime
    USING (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)""")
    op.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON {table} TO rights360_runtime")


def upgrade():
    # ── 1. Plans (catalog — not org-scoped, but RLS by org visibility) ──────
    # Plans are global catalog rows; use a sentinel org policy (visible to all).
    op.create_table("saas_plans",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("tier", sa.String(20), nullable=False),
        sa.Column("price_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="XOF"),
        sa.Column("billing_cycle", sa.String(10), nullable=False, server_default="monthly"),
        sa.Column("module_set", sa.JSON(), nullable=False),
        sa.Column("max_users", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("max_works", sa.Integer(), nullable=False, server_default="1000"),
        sa.Column("storage_gb", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("tier IN ('free','starter','pro','enterprise') AND billing_cycle IN ('monthly','yearly')", name="plan_tier_valid"),
        sa.UniqueConstraint("tier", name="plan_tier_unique"))

    # ── 2. Subscriptions ────────────────────────────────────────────────────
    op.create_table("saas_subscriptions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="trialing"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("canceled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('trialing','active','past_due','canceled')", name="sub_status_valid"),
        sa.UniqueConstraint("organization_id", name="sub_org_unique"))

    # ── 3. Quota usage ──────────────────────────────────────────────────────
    op.create_table("saas_quota_usage",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("resource", sa.String(30), nullable=False),
        sa.Column("used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("limit_value", sa.Integer(), nullable=False),
        sa.Column("period", sa.String(10), nullable=False, server_default="current"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("resource IN ('users','works','storage_gb','operators','licenses') AND used>=0 AND limit_value>=0", name="quota_valid"),
        sa.UniqueConstraint("organization_id", "resource", "period", name="quota_resource_unique"))

    # ── 4. Demo instances (ephemeral, no real affiliation) ──────────────────
    op.create_table("saas_demo_instances",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("template", sa.String(40), nullable=False, server_default="bgda_synthetic"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('active','expired','purged') AND template LIKE '%_synthetic'", name="demo_valid"))

    # ── 5. Contracts (CGU/SLA acceptance ledger) ────────────────────────────
    op.create_table("saas_contracts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("contract_type", sa.String(20), nullable=False),
        sa.Column("version", sa.String(20), nullable=False),
        sa.Column("accepted_by", sa.Uuid(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("contract_type IN ('cgu','sla','privacy','reversibility')", name="contract_type_valid"))

    # ── 6. RLS on org-scoped tables (plans use a sentinel — visible to all) ──
    for t in ORG_TABLES:
        _rls(t)
    # Plans: RLS but with a permissive policy (catalog visible to any tenant).
    op.execute("ALTER TABLE saas_plans ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE saas_plans FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_scope ON saas_plans FOR ALL TO rights360_runtime
    USING (organization_id IS NULL OR organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (organization_id IS NULL OR organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)""")
    op.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON saas_plans TO rights360_runtime")
    # Demo instances: org-scoped RLS.
    _rls("saas_demo_instances")


def downgrade():
    for t in reversed(NEW_TABLES):
        op.drop_table(t)
