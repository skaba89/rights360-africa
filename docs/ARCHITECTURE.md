# Architecture — Rights360 Africa

Rights360 Africa is a multi-tenant SaaS platform for collective rights
management (music, neighbouring rights, audiovisual) tailored to African
collective-management organisations (CMOs). It is operated by DataSphere
Innovation Guinée (DSIG).

## High-level layout

```
            ┌──────────────────────────────────────────────┐
            │  GitHub Actions CI (.github/workflows/ci.yml) │
            │   api job (pure unit tests, SAST, secret scan)│
            │   docker job (integration + E2E, ~15 min)     │
            └──────────────────────┬───────────────────────┘
                                   │ builds + qualifies
            ┌──────────────────────▼───────────────────────┐
            │  Docker image (backend/Dockerfile)           │
            │   python:3.12-slim, uvicorn app.main:app:8000│
            └──────────────────────┬───────────────────────┘
                                   │ docker compose
   ┌───────────────────────────────┼───────────────────────────────┐
   │                               │                               │
┌──▼─────────┐  ┌────────────▼──────────────┐  ┌──────────────▼─────┐
│ FastAPI API │  │ PostgreSQL 16 (+ RLS)     │  │ Redis (sessions,   │
│ backend/app│  │ 104 ORM tables, 41 migr.  │  │ rate-limit buckets)│
└─────────────┘  └───────────────────────────┘  └────────────────────┘
```

Three compose flavours:
- `compose.yaml` — base (DEV).
- `compose.rec.yaml` — REC (recette) qualification.
- `compose.prod.yaml` — PROD.

## Backend module map (`backend/app/`, 51 modules)

### Entry + config
- `main.py` — FastAPI app, lifespan startup checks, router aggregation.
- `db.py` — `get_engine()` (lru_cached), two engines: `rights360` (migration
  owner, DDL) + `rights360_runtime` (least-privilege runtime role).
- `startup_checks.py` — fail-fast MFA key validation on lifespan startup.
- `provision_runtime.py` — creates/alters the runtime role (NOSUPERUSER
  NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS), REVOKE CREATE on public,
  GRANT USAGE. Enforces password ≥ 24 chars + distinct from migration password.

### Multi-tenancy + security core
- `tenant.py` — `tenant_transaction(org)`: opens a connection that sets the
  RLS policy variable, so every query is scoped to one organisation.
- `permissions.py` — `require_permission(action)`: FastAPI dependency that
  checks the identity's RBAC permissions.
- `module_access.py` — `require_enabled_module(conn, key)`: per-tenant module
  flags (organizations can enable only what they pay for).
- `auth.py` — password hashing (argon2), token issue/verify.
- `mfa.py` — TOTP MFA, Fernet-encrypted secrets, recovery codes, step-up.
- `login_limits.py` — per-IP/account rate-limit buckets (Redis-backed).
- `exploitation.py` — `audit()`: append-only audit_events (JSONB details).

### Domain modules (one router each, tenant-isolated via RLS)
- **Catalog**: `artists.py`, `works.py`, `media.py`, `media_intelligence.py`,
  `acoustic.py` + `acoustic_api.py` (experimental spectral matching).
- **Rights**: `legal.py`, `rights_advanced.py`, `exploitation.py`,
  `distribution.py`, `royalty_billing.py` / `royalty_distribution.py`.
- **Finance**: `finance.py` (SYSCOHADA), `accounting.py`, `payments.py`,
  `payouts.py`, `tariffs.py`, `commerce.py` (SaaS entitlements).
- **Operations**: `field_mobile.py` + `field_control.py` (offline missions),
  `ged.py` (document management), `documents.py`, `operations.py`.
- **Platform**: `members.py`, `memberships.py`, `invitations.py` /
  `member_invitations.py`, `organizations`, `platform_admin.py`,
  `saas.py`, `analytics.py`, `dw.py` (data warehouse), `interop.py`,
  `exchange.py` (catalog exchange), `ux.py`, `search.py` (global search).

### Bootstrap (DEV/REC seeding)
- `bootstrap_account.py` — interactive first-admin CLI.
- `bootstrap_seed.py` — non-interactive env-var-driven admin seed
  (gated by `RIGHTS360_DEV_BOOTSTRAP=1`, idempotent, non-destructive).
- `bootstrap_platform_admin.py` — grant/revoke platform access (requires MFA).

## Data layer

- **104 ORM classes** in `models.py` (SQLAlchemy 2.0 `DeclarativeBase` +
  `Mapped` annotations). 41 Alembic migrations in `backend/migrations/`.
- **Row-Level Security (RLS)** is the tenancy boundary: every table carries an
  `organization_id` column + an RLS policy; the runtime role never sees rows
  from other tenants even if a query omits the filter. `tenant_transaction`
  sets the policy variable per connection.
- **Audit trail**: `audit_events` (BigInt Identity PK, JSONB `details`)
  captures every privileged action, scoped by `organization_id` + `actor_id`.

## Security boundaries

| Boundary | Mechanism |
|---|---|
| Tenant isolation | PostgreSQL RLS + `tenant_transaction` policy variable |
| Authentication | argon2 password hash + opaque session token (hashed at rest) |
| MFA | TOTP (Fernet-encrypted secret), recovery codes, step-up for privileged ops |
| RBAC | `require_permission(action)` dependency, role check on `memberships.role` |
| Rate limiting | `login_buckets` (Redis) per IP + account |
| Runtime least-privilege | `rights360_runtime` role: NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS, USAGE only on public |
| Secrets | `MFA_ENCRYPTION_KEY` validated at startup (fail-fast); DB passwords distinct (migration vs runtime) |
| DevSecOps CI | Bandit SAST (HIGH gate), pip-audit / Trivy SCA, secret scan, SBOM |

## CI pipeline

`.github/workflows/ci.yml` defines two jobs:

1. **api** (`timeout-minutes: 10`, ~1 min) — install dev deps, secret scan,
   Bandit SAST, `pytest` (pure unit tests). Fast feedback gate.
2. **docker** (`timeout-minutes: 20`, ~15 min) — build image, Trivy scan
   (HIGH/CRITICAL gate), start ephemeral stack, run migrations, execute ~30
   module integration checks (`backend/scripts/*_check.py`), browser E2E
   (Playwright: offline qualif, authenticated business flow, admin MFA enrol).

The 20-min docker timeout (PR #83) gives a 5-min safety margin over the
observed ~15-min runtime, so runs complete reliably without spurious
cancellation.

## Deployment targets

- **DEV** — local `docker compose up` (+ `bootstrap_seed.py` for first admin).
- **REC** — `compose.rec.yaml`, used for recette + load testing + PRA dry-runs.
- **PROD** — `compose.prod.yaml`, target for the institutional pilot.

See `docs/ROADMAP_99.md` for the 99-step operational roadmap and
`docs/RELEASE_READINESS.md` for the release criteria.
