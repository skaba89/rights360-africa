"""PHASE 10 — Interopérabilité internationale.

Adds CSV/Excel import + structured CSV export, import rejection reports,
partner API client registry, outgoing webhooks + delivery ledger, and a
DDEX/WIPO standards info stub — on top of the existing JSON v1 import/export
(``exchange.py``). **"Jamais d'accès partenaire inventé ni certification
internationale prétendue."** No real partner connection is established; the
partner registry + webhooks are configuration surfaces until the
``interop_partner_access_enabled`` flag is lifted + a real contract exists.

Non-destructive: 4 new tables; no ALTER to existing exchange/artists/works.
Roadmap target: Interop 40 -> 70.

Tables (all org-scoped, RLS tenant_scope, ON DELETE CASCADE on org FKs):
  interop_import_reports       CSV/Excel/JSON import runs + rejection details
  interop_partners             partner API client registry (v1/v2, base_url, creds ref)
  interop_webhooks             outgoing webhook subscriptions (event, target_url, secret)
  interop_webhook_deliveries   delivery ledger (status, attempt, response_code)
platform_settings seed: interop_partner_access_enabled = 'false'.
"""
import sqlalchemy as sa
from alembic import op

revision = "0036"
down_revision = "0035"  # PHASE 10 chains after PHASE 9 dw
branch_labels = None
depends_on = None

NEW_TABLES = ["interop_import_reports", "interop_partners", "interop_webhooks", "interop_webhook_deliveries"]


def _rls(table):
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY tenant_scope ON {table} FOR ALL TO rights360_runtime
    USING (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)""")
    op.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON {table} TO rights360_runtime")


def upgrade():
    # ── 1. Import reports (CSV/Excel/JSON runs + rejection details) ──────────
    op.create_table("interop_import_reports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_format", sa.String(10), nullable=False),
        sa.Column("source_name", sa.String(200), nullable=False, server_default=""),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("accepted_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rejected_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("report_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="completed"),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("source_format IN ('csv','excel','json') AND status IN ('completed','partial','failed')", name="import_report_valid"),
        sa.CheckConstraint("total_rows>=accepted_rows+rejected_rows", name="import_rows_valid"))

    # ── 2. Partner API client registry ───────────────────────────────────────
    op.create_table("interop_partners",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("api_version", sa.String(10), nullable=False, server_default="v1"),
        sa.Column("base_url", sa.String(300), nullable=True),
        sa.Column("credentials_ref", sa.String(200), nullable=True),
        sa.Column("standard", sa.String(20), nullable=False, server_default="internal"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("api_version IN ('v1','v2') AND standard IN ('internal','ddex','wipo_connect','cisac')", name="partner_valid"),
        sa.UniqueConstraint("organization_id", "name", name="partner_name_unique"))

    # ── 3. Outgoing webhooks ─────────────────────────────────────────────────
    op.create_table("interop_webhooks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event", sa.String(40), nullable=False),
        sa.Column("target_url", sa.String(500), nullable=False),
        sa.Column("secret_hash", sa.String(64), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("event IN ('artist.created','work.created','license.approved','payout.executed','document.archived','distribution.closed')", name="webhook_event_valid"))

    # ── 4. Webhook delivery ledger ───────────────────────────────────────────
    op.create_table("interop_webhook_deliveries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("webhook_id", sa.Uuid(), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("response_code", sa.Integer(), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('pending','success','failed','skipped') AND attempt>=0", name="delivery_valid"))

    # ── 5. Platform flag: no invented partner access ─────────────────────────
    op.execute("INSERT INTO platform_settings(key,value,updated_by) VALUES ('interop_partner_access_enabled','false','00000000-0000-0000-0000-000000000000') ON CONFLICT (key) DO NOTHING")

    # ── 6. RLS on the 4 new tables ───────────────────────────────────────────
    for t in NEW_TABLES:
        _rls(t)


def downgrade():
    for t in reversed(NEW_TABLES):
        op.drop_table(t)
