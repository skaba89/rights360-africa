"""PHASE 8 — Media intelligence et IA.

Extends the existing media flow (0024: ``media_observations`` + ``media_reviews``
+ 0025 ``acoustic_references`` WAV fingerprints + ``acoustic.py`` similarity)
with the intelligence layer the roadmap requires (Media/IA 30 -> 65):
authorized radio/TV sources, confidence scores + identification status, human
validation queue, anomalies/doublons, revenue forecasts, legal test corpus +
precision/recall metrics, institutional AI assistant stub. **"Jamais de
facturation automatique sur reconnaissance non vérifiée."**

Non-destructive: media_observations + media_reviews keep their schema; new
nullable columns added (source_id/confidence_score/identification_status). The
auto-billing flag is a platform setting seeded to FALSE -> no recognition
result ever triggers billing until a human review confirms it (the existing
human_review_required guard in acoustic.py stays authoritative).

Tables (all org-scoped, RLS tenant_scope, ON DELETE CASCADE on org FKs):
  media_sources              authorized radio/tv/streaming sources
  media_anomalies            duplicate/anomaly/missing detection ledger
  media_revenue_forecasts    per-work/source/period revenue forecasts
  media_corpus               legal test corpus (observation -> expected work)
  media_metrics              model precision/recall/FN/latency/cost

ALTER media_observations: +source_id, +confidence_score, +identification_status
ALTER media_reviews:       +confidence_score
platform_settings seed: media_auto_billing_enabled = 'false'.
"""
import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"  # PHASE 8 chains after PHASE 7 field (now on phase-6 6becebba)
branch_labels = None
depends_on = None

NEW_TABLES = ["media_sources", "media_anomalies", "media_revenue_forecasts",
              "media_corpus", "media_metrics"]


def _rls(table):
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY tenant_scope ON {table} FOR ALL TO rights360_runtime
    USING (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)""")
    op.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON {table} TO rights360_runtime")


def upgrade():
    # ── 1. Authorized sources (radio/tv/streaming) ──────────────────────────
    op.create_table("media_sources",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("access_type", sa.String(20), nullable=False, server_default="official"),
        sa.Column("jurisdiction", sa.String(60), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("kind IN ('radio','tv','streaming') AND access_type IN ('official','scraped','partner')", name="source_kind_valid"),
        sa.UniqueConstraint("organization_id", "name", name="source_name_unique"))

    # ── 2. Anomalies / doublons ledger ───────────────────────────────────────
    op.create_table("media_anomalies",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("observation_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("detail", sa.String(500), nullable=False, server_default=""),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("resolved_by", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('duplicate','anomaly','missing','mismatch')", name="anomaly_kind_valid"))

    # ── 3. Revenue forecasts (never auto-billed) ─────────────────────────────
    op.create_table("media_revenue_forecasts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("work_id", sa.Uuid(), nullable=True),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("forecast_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("confidence", sa.Numeric(3, 2), nullable=False),
        sa.Column("model_version", sa.String(40), nullable=False),
        sa.Column("generated_by", sa.Uuid(), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("confidence BETWEEN 0.00 AND 1.00 AND forecast_amount>=0", name="forecast_valid"))

    # ── 4. Legal test corpus (observation -> expected work) ──────────────────
    op.create_table("media_corpus",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("observation_payload", sa.JSON(), nullable=False),
        sa.Column("expected_work_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("length(label) BETWEEN 1 AND 120", name="corpus_label_valid"))

    # ── 5. Model metrics (precision/recall/FN/latency/cost) ──────────────────
    op.create_table("media_metrics",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("model_version", sa.String(40), nullable=False),
        sa.Column("precision", sa.Numeric(5, 4), nullable=False),
        sa.Column("recall", sa.Numeric(5, 4), nullable=False),
        sa.Column("false_positives", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("cost", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("precision BETWEEN 0 AND 1 AND recall BETWEEN 0 AND 1 AND latency_ms>=0", name="metrics_valid"))

    # ── 6. Extend media_observations + media_reviews (nullable) ──────────────
    op.add_column("media_observations", sa.Column("source_id", sa.Uuid(), nullable=True))
    op.add_column("media_observations", sa.Column("confidence_score", sa.Numeric(3, 2), nullable=True))
    op.add_column("media_observations", sa.Column("identification_status", sa.String(20), nullable=False, server_default="pending"))
    op.execute("ALTER TABLE media_observations DROP CONSTRAINT IF EXISTS media_duration_valid")
    op.execute("""ALTER TABLE media_observations ADD CONSTRAINT media_duration_valid
        CHECK (duration_seconds BETWEEN 1 AND 86400
               AND (confidence_score IS NULL OR confidence_score BETWEEN 0.00 AND 1.00)
               AND identification_status IN ('pending','identified','rejected','ambiguous'))""")
    op.add_column("media_reviews", sa.Column("confidence_score", sa.Numeric(3, 2), nullable=True))
    op.execute("GRANT UPDATE ON media_observations TO rights360_runtime")  # patch confidence/identification_status

    # ── 7. Platform flag: never auto-bill on unverified recognition ─────────
    op.execute("INSERT INTO platform_settings(key,value,updated_by) VALUES ('media_auto_billing_enabled','false','00000000-0000-0000-0000-000000000000') ON CONFLICT (key) DO NOTHING")

    # ── 8. RLS on the 5 new org-scoped tables ───────────────────────────────
    for t in NEW_TABLES:
        _rls(t)


def downgrade():
    op.execute("ALTER TABLE media_observations DROP CONSTRAINT IF EXISTS media_duration_valid")
    op.execute("""ALTER TABLE media_observations ADD CONSTRAINT media_duration_valid
        CHECK (duration_seconds BETWEEN 1 AND 86400)""")
    op.drop_column("media_reviews", "confidence_score")
    op.drop_column("media_observations", "identification_status")
    op.drop_column("media_observations", "confidence_score")
    op.drop_column("media_observations", "source_id")
    for t in reversed(NEW_TABLES):
        op.drop_table(t)
