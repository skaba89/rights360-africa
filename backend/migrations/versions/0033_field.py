"""PHASE 7 — Contrôle terrain et mobile.

Extends the existing field flow (0023: ``field_visits`` with agent_id + GPS e6 +
finding + license_snapshot + payload_hash idempotence + PWA offline coffre)
with the enterprise capabilities the roadmap requires (Terrain 65 -> 82):
dedicated agent role, missions/tournées, device management, visit attachments
(photos/justificatifs), report signatures, license-status verification, sync
conflict management. **"Pas de surveillance GPS permanente par défaut ; pas
d'auth offline complète tant que non sécurisée/qualifiée."**

Non-destructive: the existing field_visits schema + its integrity CC stay
intact; new columns are nullable. The two behavioral flags (offline auth /
GPS tracking) are platform settings seeded to FALSE -> the existing PWA +
sync flow is unchanged until a flag is lifted (qualification pending).

Tables (all org-scoped, RLS tenant_scope):
  field_missions            planned tours assigned to an agent
  field_mission_stops       ordered operator stops within a mission
  field_devices             enrolled agent devices (android/ios/web)
  field_visit_attachments   photos / justificatifs (content-addressed)
  field_visit_signatures    signed constats (one signature per visit)
  field_sync_conflicts      resilient-sync conflict ledger + resolution

ALTER field_visits: +license_status, +mission_id, +device_id (all nullable).
platform_settings seeds: field_offline_auth_enabled / field_gps_tracking_enabled
= 'false'.
"""
import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"  # PHASE 7 chains after PHASE 6 GED
branch_labels = None
depends_on = None

NEW_TABLES = ["field_missions", "field_mission_stops", "field_devices",
              "field_visit_attachments", "field_visit_signatures", "field_sync_conflicts"]


def _rls(table):
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY tenant_scope ON {table} FOR ALL TO rights360_runtime
    USING (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)""")
    op.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON {table} TO rights360_runtime")


def upgrade():
    # ── 1. Missions (planned tours assigned to an agent) ────────────────────
    op.create_table("field_missions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned"),
        sa.Column("planned_date", sa.Date(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('planned','active','completed','cancelled')", name="mission_status_valid"))

    # ── 2. Mission stops (ordered operator visits within a mission) ─────────
    op.create_table("field_mission_stops",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("mission_id", sa.Uuid(), sa.ForeignKey("field_missions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("operator_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("notes", sa.String(2000), nullable=False, server_default=""),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("sequence>0 AND status IN ('pending','done','skipped')", name="stop_valid"),
        sa.UniqueConstraint("organization_id", "mission_id", "sequence", name="stop_sequence_unique"))

    # ── 3. Devices (enrolled agent devices) ─────────────────────────────────
    op.create_table("field_devices",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("device_label", sa.String(120), nullable=False),
        sa.Column("platform", sa.String(10), nullable=False),
        sa.Column("fingerprint", sa.String(128), nullable=False),
        sa.Column("enrolled_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("platform IN ('android','ios','web')", name="device_platform_valid"),
        sa.UniqueConstraint("organization_id", "fingerprint", name="device_fingerprint_unique"))

    # ── 4. Visit attachments (photos / justificatifs) ────────────────────────
    op.create_table("field_visit_attachments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("visit_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("object_key", sa.String(256), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["visit_id"], ["field_visits.id"], ondelete="CASCADE"),
        sa.CheckConstraint("kind IN ('photo','justificatif') AND size_bytes BETWEEN 1 AND 10485760", name="attachment_valid"),
        sa.UniqueConstraint("organization_id", "visit_id", "sha256", name="attachment_dedup_unique"))

    # ── 5. Visit signatures (signed constats) ───────────────────────────────
    op.create_table("field_visit_signatures",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("visit_id", sa.Uuid(), nullable=False),
        sa.Column("signer_id", sa.Uuid(), nullable=False),
        sa.Column("signer_role", sa.String(20), nullable=False),
        sa.Column("signature_hash", sa.String(64), nullable=False),
        sa.Column("signed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["visit_id"], ["field_visits.id"], ondelete="CASCADE"),
        sa.CheckConstraint("length(signature_hash)=64", name="signature_hash_valid"),
        sa.UniqueConstraint("organization_id", "visit_id", name="signature_visit_unique"))

    # ── 6. Sync conflicts (resilient-sync conflict ledger + resolution) ─────
    op.create_table("field_sync_conflicts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("visit_id", sa.Uuid(), nullable=False),
        sa.Column("conflict_kind", sa.String(20), nullable=False),
        sa.Column("server_payload", sa.JSON(), nullable=False),
        sa.Column("client_payload", sa.JSON(), nullable=False),
        sa.Column("resolved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("resolved_by", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("conflict_kind IN ('duplicate','diverged','timestamp')", name="conflict_kind_valid"))

    # ── 7. Extend field_visits (nullable, non-destructive) ──────────────────
    op.add_column("field_visits", sa.Column("license_status", sa.String(20), nullable=True))
    op.add_column("field_visits", sa.Column("mission_id", sa.Uuid(), nullable=True))
    op.add_column("field_visits", sa.Column("device_id", sa.Uuid(), nullable=True))
    op.execute("ALTER TABLE field_visits DROP CONSTRAINT IF EXISTS visit_finding_valid")
    op.execute("""ALTER TABLE field_visits ADD CONSTRAINT visit_finding_valid
        CHECK (finding IN ('observed','suspected_noncompliance','followup')
               AND (license_status IS NULL OR license_status IN ('valid','expired','none')) )""")
    op.execute("GRANT UPDATE ON field_visits TO rights360_runtime")  # patch license_status/mission_id/device_id

    # ── 8. Platform flags (default FALSE -> existing PWA/sync flow unchanged) ─
    for key in ("field_offline_auth_enabled", "field_gps_tracking_enabled"):
        op.execute(f"INSERT INTO platform_settings(key,value,updated_by) VALUES ('{key}','false','00000000-0000-0000-0000-000000000000') ON CONFLICT (key) DO NOTHING")

    # ── 9. RLS on the 6 new org-scoped tables ───────────────────────────────
    for t in NEW_TABLES:
        _rls(t)


def downgrade():
    op.execute("ALTER TABLE field_visits DROP CONSTRAINT IF EXISTS visit_finding_valid")
    op.execute("""ALTER TABLE field_visits ADD CONSTRAINT visit_finding_valid
        CHECK (finding IN ('observed','suspected_noncompliance','followup'))""")
    op.drop_column("field_visits", "device_id")
    op.drop_column("field_visits", "mission_id")
    op.drop_column("field_visits", "license_status")
    for t in reversed(NEW_TABLES):
        op.drop_table(t)
