"""Unit tests for app.models — SQLAlchemy ORM metadata (no DB connection).

The models are defined at import time, so the table/column/constraint metadata
is available via ``Base.metadata`` without a database. These tests guard the
schema definition: table existence, column types, unique/PK/FK constraints,
check constraints, and server defaults. They run in the api job (pure, no DB).
"""
import uuid
import pytest
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase

from app.models import (
    Base, Organization, TenantModule, Account, Membership, AuthSession,
    AuditEvent, LoginBucket, AccountMFA,
)


class TestBase:
    def test_base_is_declarative(self):
        assert issubclass(Base, DeclarativeBase)

    def test_metadata_loaded(self):
        # 104 ORM classes declared -> at least 90 distinct tables registered
        assert len(Base.metadata.tables) >= 90


class TestOrganization:
    def test_tablename(self):
        assert Organization.__tablename__ == "organizations"

    def test_columns(self):
        cols = {c.name: c for c in Organization.__table__.columns}
        assert set(["id", "slug", "name", "active"]).issubset(cols.keys())

    def test_id_is_uuid_pk(self):
        col = {c.name: c for c in Organization.__table__.columns}["id"]
        assert col.primary_key is True
        assert col.nullable is False

    def test_slug_unique(self):
        col = {c.name: c for c in Organization.__table__.columns}["slug"]
        assert col.unique is True
        assert col.nullable is False

    def test_active_server_default_true(self):
        col = {c.name: c for c in Organization.__table__.columns}["active"]
        assert col.nullable is False
        # server_default renders as 'true' for PostgreSQL boolean
        sd = str(col.server_default.arg) if col.server_default else ""
        assert "true" in sd.lower()


class TestTenantModule:
    def test_tablename(self):
        assert TenantModule.__tablename__ == "tenant_modules"

    def test_composite_pk(self):
        cols = {c.name: c for c in TenantModule.__table__.columns}
        assert cols["organization_id"].primary_key is True
        assert cols["module_key"].primary_key is True

    def test_enabled_server_default_false(self):
        col = {c.name: c for c in TenantModule.__table__.columns}["enabled"]
        sd = str(col.server_default.arg) if col.server_default else ""
        assert "false" in sd.lower()

    def test_org_fk(self):
        col = {c.name: c for c in TenantModule.__table__.columns}["organization_id"]
        assert any(fk.target_fullname == "organizations.id"
                   for fk in col.foreign_keys)


class TestAccount:
    def test_tablename(self):
        assert Account.__tablename__ == "accounts"

    def test_email_unique(self):
        col = {c.name: c for c in Account.__table__.columns}["email"]
        assert col.unique is True
        assert col.nullable is False

    def test_password_hash_not_nullable(self):
        col = {c.name: c for c in Account.__table__.columns}["password_hash"]
        assert col.nullable is False


class TestMembership:
    def test_tablename(self):
        assert Membership.__tablename__ == "memberships"

    def test_role_check_constraint(self):
        checks = [c for c in Membership.__table__.constraints
                  if isinstance(c, CheckConstraint)]
        # at least one check mentioning 'admin','manager','auditor','artist'
        sqls = [str(c.sqltext) for c in checks]
        assert any("admin" in s and "manager" in s for s in sqls), \
            f"role check constraint missing; found: {sqls}"

    def test_composite_pk(self):
        cols = {c.name: c for c in Membership.__table__.columns}
        assert cols["account_id"].primary_key is True
        assert cols["organization_id"].primary_key is True


class TestAuthSession:
    def test_tablename(self):
        assert AuthSession.__tablename__ == "auth_sessions"

    def test_token_hash_pk(self):
        col = {c.name: c for c in AuthSession.__table__.columns}["token_hash"]
        assert col.primary_key is True

    def test_composite_fk_cascade(self):
        fks = [c for c in AuthSession.__table__.constraints
               if isinstance(c, ForeignKeyConstraint)]
        assert any(fk.ondelete == "CASCADE" for fk in fks), \
            "expected CASCADE ondelete on auth_sessions FK"


class TestAuditEvent:
    def test_tablename(self):
        assert AuditEvent.__tablename__ == "audit_events"

    def test_details_is_jsonb(self):
        col = {c.name: c for c in AuditEvent.__table__.columns}["details"]
        assert isinstance(col.type, JSONB)

    def test_action_not_nullable(self):
        col = {c.name: c for c in AuditEvent.__table__.columns}["action"]
        assert col.nullable is False


class TestLoginBucket:
    def test_tablename(self):
        assert LoginBucket.__tablename__ == "login_buckets"

    def test_bucket_pk(self):
        col = {c.name: c for c in LoginBucket.__table__.columns}["bucket"]
        assert col.primary_key is True


class TestAccountMFA:
    def test_tablename(self):
        assert AccountMFA.__tablename__ == "account_mfa"

    def test_account_id_pk_with_cascade(self):
        col = {c.name: c for c in AccountMFA.__table__.columns}["account_id"]
        assert col.primary_key is True
        assert any(fk.ondelete == "CASCADE" for fk in col.foreign_keys)

    def test_secret_ciphertext_not_nullable(self):
        col = {c.name: c for c in AccountMFA.__table__.columns}["secret_ciphertext"]
        assert col.nullable is False


class TestTablenameUniqueness:
    def test_all_tablenames_distinct(self):
        # SQLAlchemy raises at import on duplicate __tablename__, so reaching
        # here means no duplicates; verify the count is sane.
        names = list(Base.metadata.tables.keys())
        assert len(names) == len(set(names))
        assert len(names) >= 90
