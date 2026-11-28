"""PHASE 12 — Cybersécurité et DevSecOps.

Adds the DevSecOps tracking surfaces the existing security stack (argon2 + TOTP
anti-rejeu + rate limiting + RLS + CSP strict + audit_events) lacked: a dedicated
security event log, a secrets registry (metadata — never the secrets themselves),
a vulnerability findings feed (SAST/SCA tracking), and an SBOM (software bill of
materials). Plus a CI secret-scan step + SECURITY.md documenting the OWASP Top 10
posture. **"Ne pas déclarer invulnérable."** — the posture endpoint + SECURITY.md
explicitly list what is verified vs. pending.

Non-destructive: 4 new tables; no ALTER to existing auth/mfa/audit tables.
Roadmap target: DevSecOps 70 -> 88.

Tables (all org-scoped, RLS tenant_scope, ON DELETE CASCADE):
  security_events          security event log (kind, severity, actor, ip_hash)
  secrets_registry         secrets metadata (key_name, rotation_due, owner) — no values
  vulnerability_findings   SAST/SCA findings (scanner, severity, cve, status)
  sbom_components          software bill of materials (component, version, license)
"""
import sqlalchemy as sa
from alembic import op

revision = "0038"
down_revision = "0037"  # PHASE 12 chains after PHASE 11 ux
branch_labels = None
depends_on = None

NEW_TABLES = ["security_events", "secrets_registry", "vulnerability_findings", "sbom_components"]


def _rls(table):
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY tenant_scope ON {table} FOR ALL TO rights360_runtime
    USING (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (organization_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)""")
    op.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON {table} TO rights360_runtime")


def upgrade():
    # ── 1. Security event log ───────────────────────────────────────────────
    op.create_table("security_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_kind", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False, server_default="info"),
        sa.Column("detail", sa.String(1000), nullable=False, server_default=""),
        sa.Column("actor", sa.Uuid(), nullable=True),
        sa.Column("ip_hash", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("severity IN ('info','low','medium','high','critical')", name="sec_event_severity_valid"))
    op.create_index("ix_sec_events_org_severity", "security_events", ["organization_id", "severity", "created_at"])

    # ── 2. Secrets registry (metadata only — never the secret values) ───────
    op.create_table("secrets_registry",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key_name", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("rotation_due_at", sa.Date(), nullable=True),
        sa.Column("last_rotated_at", sa.Date(), nullable=True),
        sa.Column("owner_role", sa.String(20), nullable=False, server_default="admin"),
        sa.Column("notes", sa.String(500), nullable=False, server_default=""),
        sa.CheckConstraint("kind IN ('api_key','db_password','signing_key','oauth_secret','storage_credentials','other')", name="secret_kind_valid"),
        sa.UniqueConstraint("organization_id", "key_name", name="secret_key_unique"))

    # ── 3. Vulnerability findings (SAST/SCA tracking) ───────────────────────
    op.create_table("vulnerability_findings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scanner", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("cve", sa.String(30), nullable=True),
        sa.Column("component", sa.String(120), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("severity IN ('info','low','medium','high','critical') AND status IN ('open','accepted','resolved','false_positive')", name="vuln_valid"))

    # ── 4. SBOM (software bill of materials) ────────────────────────────────
    op.create_table("sbom_components",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("component", sa.String(120), nullable=False),
        sa.Column("version", sa.String(60), nullable=False),
        sa.Column("license", sa.String(80), nullable=True),
        sa.Column("supplier", sa.String(120), nullable=True),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "component", "version", name="sbom_component_unique"))

    # ── 5. RLS on the 4 new tables ──────────────────────────────────────────
    for t in NEW_TABLES:
        _rls(t)


def downgrade():
    for t in reversed(NEW_TABLES):
        op.drop_table(t)
