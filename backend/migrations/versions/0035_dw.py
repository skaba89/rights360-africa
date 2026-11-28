"""PHASE 9 — Data warehouse et BI.

Adds a lightweight dimensional DW layer on top of the transactional schema
(dimensional modeling: artists/works/operators/periods dimensions +
broadcast/invoice/distribution facts) with idempotent ETL pipelines, a data
catalog, KPI snapshots for executive dashboards, and period-comparison reads.
**"Éviter une infra disproportionnée pour les premiers clients"** — no separate
database, no dbt: the DW lives in ``dw_*`` tables in the same Postgres, RLS-
isolated per tenant. Roadmap target: DW/BI 20 -> 60.

Non-destructive: all new tables; no ALTER to existing transactional tables. The
ETL is manual-trigger (POST /pipelines/{name}/run) until the
``dw_auto_refresh_enabled`` flag is lifted — no automatic refresh that could
load the OLTP base.

Tables (all org-scoped, RLS tenant_scope, ON DELETE CASCADE on org FK):
  dw_dim_artist / dw_dim_work / dw_dim_operator   SCD-style dimensions
  dw_dim_period                                    time dimension (year/quarter/month/week)
  dw_fact_broadcast / dw_fact_invoice / dw_fact_distribution   fact tables
  dw_pipeline_runs      idempotent ETL run ledger (checksum dedup)
  dw_data_catalog       data catalog (table, description, sensitivity)
  dw_kpi_snapshots      KPI snapshots for dashboards + period comparison
platform_settings seed: dw_auto_billing_enabled = 'false'.
"""
import sqlalchemy as sa
from alembic import op

revision = "0035"
down_revision = "0034"  # PHASE 9 chains after PHASE 8 media
branch_labels = None
depends_on = None

DIM_TABLES = ["dw_dim_artist", "dw_dim_work", "dw_dim_operator", "dw_dim_period"]
FACT_TABLES = ["dw_fact_broadcast", "dw_fact_invoice", "dw_fact_distribution"]
OTHER_TABLES = ["dw_pipeline_runs", "dw_data_catalog", "dw_kpi_snapshots"]
NEW_TABLES = DIM_TABLES + FACT_TABLES + OTHER_TABLES


def _rls(table):
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY tenant_scope ON {table} FOR ALL TO rights360_runtime
    USING (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)""")
    op.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON {table} TO rights360_runtime")


def upgrade():
    # ── 1. Dimensions (SCD-style: valid_from/valid_to for historization) ────
    op.create_table("dw_dim_artist",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("artist_id", sa.Uuid(), nullable=False),
        sa.Column("member_number", sa.String(50), nullable=False),
        sa.Column("legal_name", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("valid_to IS NULL OR valid_to>valid_from", name="dim_artist_validity"))
    op.create_index("ix_dim_artist_src", "dw_dim_artist", ["organization_id", "artist_id"])

    op.create_table("dw_dim_work",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("work_id", sa.Uuid(), nullable=False),
        sa.Column("reference", sa.String(50), nullable=False),
        sa.Column("title", sa.String(250), nullable=False),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("valid_to IS NULL OR valid_to>valid_from", name="dim_work_validity"))
    op.create_index("ix_dim_work_src", "dw_dim_work", ["organization_id", "work_id"])

    op.create_table("dw_dim_operator",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("operator_id", sa.Uuid(), nullable=False),
        sa.Column("reference", sa.String(50), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("valid_to IS NULL OR valid_to>valid_from", name="dim_operator_validity"))
    op.create_index("ix_dim_operator_src", "dw_dim_operator", ["organization_id", "operator_id"])

    op.create_table("dw_dim_period",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("date_value", sa.Date(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("quarter", sa.Integer(), nullable=False),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("week", sa.Integer(), nullable=False),
        sa.CheckConstraint("quarter BETWEEN 1 AND 4 AND month BETWEEN 1 AND 12 AND week BETWEEN 1 AND 53", name="period_valid"),
        sa.UniqueConstraint("organization_id", "date_value", name="period_date_unique"))

    # ── 2. Fact tables ───────────────────────────────────────────────────────
    op.create_table("dw_fact_broadcast",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("operator_id", sa.Uuid(), nullable=True),
        sa.Column("period_key", sa.Uuid(), nullable=True),
        sa.Column("aired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=False),
        sa.CheckConstraint("duration_seconds>0", name="fact_broadcast_valid"),
        sa.UniqueConstraint("organization_id", "observation_id", name="fact_broadcast_obs_unique"))

    op.create_table("dw_fact_invoice",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("license_id", sa.Uuid(), nullable=False),
        sa.Column("period_key", sa.Uuid(), nullable=True),
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.CheckConstraint("amount_minor>=0", name="fact_invoice_valid"),
        sa.UniqueConstraint("organization_id", "invoice_id", name="fact_invoice_inv_unique"))

    op.create_table("dw_fact_distribution",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("distribution_id", sa.Uuid(), nullable=False),
        sa.Column("declaration_id", sa.Uuid(), nullable=False),
        sa.Column("period_key", sa.Uuid(), nullable=True),
        sa.Column("gross_minor", sa.BigInteger(), nullable=False),
        sa.Column("commission_minor", sa.BigInteger(), nullable=False),
        sa.Column("net_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.CheckConstraint("gross_minor>=0 AND net_minor>=0 AND commission_minor>=0", name="fact_distribution_valid"),
        sa.UniqueConstraint("organization_id", "distribution_id", name="fact_distribution_dist_unique"))

    # ── 3. Pipeline runs (idempotent ETL ledger) ─────────────────────────────
    op.create_table("dw_pipeline_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("pipeline_name", sa.String(60), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rows_processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("checksum", sa.String(64), nullable=False),
        sa.Column("triggered_by", sa.Uuid(), nullable=False),
        sa.CheckConstraint("status IN ('running','completed','failed','skipped')", name="pipeline_status_valid"),
        sa.CheckConstraint("rows_processed>=0", name="pipeline_rows_valid"))

    # ── 4. Data catalog ──────────────────────────────────────────────────────
    op.create_table("dw_data_catalog",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("table_name", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("description", sa.String(500), nullable=False, server_default=""),
        sa.Column("owner_role", sa.String(20), nullable=False),
        sa.Column("sensitivity", sa.String(20), nullable=False, server_default="internal"),
        sa.Column("last_updated", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("kind IN ('dimension','fact','kpi','catalog','pipeline') AND sensitivity IN ('public','internal','confidential','restricted')", name="catalog_valid"),
        sa.UniqueConstraint("organization_id", "table_name", name="catalog_table_unique"))

    # ── 5. KPI snapshots (dashboards + period comparison) ────────────────────
    op.create_table("dw_kpi_snapshots",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kpi_name", sa.String(60), nullable=False),
        sa.Column("value_numeric", sa.Numeric(18, 2), nullable=True),
        sa.Column("value_text", sa.String(200), nullable=True),
        sa.Column("period", sa.String(20), nullable=False),
        sa.Column("snapshot_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("pipeline_run_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint("value_numeric IS NOT NULL OR value_text IS NOT NULL", name="kpi_value_valid"))

    # ── 6. Platform flag: no auto-refresh (manual ETL trigger until qualified) ─
    op.execute("INSERT INTO platform_settings(key,value,updated_by) VALUES ('dw_auto_refresh_enabled','false','00000000-0000-0000-0000-000000000000') ON CONFLICT (key) DO NOTHING")

    # ── 7. RLS on all new tables ─────────────────────────────────────────────
    for t in NEW_TABLES:
        _rls(t)


def downgrade():
    for t in reversed(NEW_TABLES):
        op.drop_table(t)
