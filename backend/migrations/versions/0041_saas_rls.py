"""PHASE 1.2 — SaaS commercial boundary hardening (non-destructive).

Tightens the RLS policy on ``saas_plans`` so institution tenants can READ the
global catalog (organization_id IS NULL) but can no longer INSERT/UPDATE/DELETE
global catalog rows. Only the DSIG platform admin (operating WITHOUT a tenant
context — app.tenant_id unset/NULL) can write global catalog rows. This closes
the risk of an institution administrator modifying global tariffs or tiers.

The previous permissive policy (0040) allowed any tenant to write
organization_id IS NULL rows via WITH CHECK. This migration drops it + installs
two restrictive policies:
  saas_plans_read  FOR SELECT — global + own rows visible to all tenants.
  saas_plans_write FOR ALL    — writes restricted to own rows OR (global row AND
                                platform-admin context where tenant_id is unset).

No schema change to columns; no data migration; reversible. RBAC changes
(remove commerce:admin from institution admin role + move create_plan to
platform_admin) are in app code, not this migration.
"""
import sqlalchemy as sa
from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None

# Expressions reused in both policies. NULLIF(...,'')::uuid yields NULL when
# app.tenant_id is unset (platform admin) or empty, the org UUID otherwise.
TENANT = "NULLIF(current_setting('app.tenant_id',true),'')::uuid"
# True only when app.tenant_id is unset (NULL) — i.e. the DSIG platform admin
# operating outside any tenant_transaction.
PLATFORM = "current_setting('app.tenant_id', true) IS NULL"


def upgrade():
    # Drop the permissive tenant_scope policy installed by 0040 on saas_plans.
    op.execute("DROP POLICY IF EXISTS tenant_scope ON saas_plans")

    # Read policy: any tenant can SELECT global catalog rows + their own rows.
    op.execute(f"""CREATE POLICY saas_plans_read ON saas_plans
        FOR SELECT TO rights360_runtime
        USING (organization_id IS NULL OR organization_id = {TENANT})""")

    # Write policy (INSERT/UPDATE/DELETE): institution tenants may only write
    # their own rows; global catalog rows (organization_id IS NULL) may only be
    # written when the platform admin context is active (app.tenant_id unset).
    op.execute(f"""CREATE POLICY saas_plans_write ON saas_plans
        FOR ALL TO rights360_runtime
        USING (organization_id = {TENANT} OR (organization_id IS NULL AND {PLATFORM}))
        WITH CHECK ((organization_id IS NULL AND {PLATFORM}) OR organization_id = {TENANT})""")


def downgrade():
    op.execute("DROP POLICY IF EXISTS saas_plans_write ON saas_plans")
    op.execute("DROP POLICY IF EXISTS saas_plans_read ON saas_plans")
    # Restore the original permissive policy from 0040.
    op.execute("""CREATE POLICY tenant_scope ON saas_plans FOR ALL TO rights360_runtime
    USING (organization_id IS NULL OR organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (organization_id IS NULL OR organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)""")
