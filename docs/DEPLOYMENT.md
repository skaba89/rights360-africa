# Deployment — Rights360 Africa

Operational deployment guide for the Rights360 Africa platform across the three
environments: **DEV** (local + feature branches), **REC** (recette / staging on
OVH), and **PROD** (production on OVH). Covers the build, the configuration
matrix, the first-admin bootstrap, migrations, and the rollback procedure.

For day-to-day operations (logs, health, backups), see
[`docs/OPERATIONS.md`](OPERATIONS.md). For the OVH hosting specifics (regions,
networking, S3 object storage), see [`docs/OVH.md`](OVH.md). For the first-admin
bootstrap procedure, see [`docs/ADMIN_BOOTSTRAP.md`](ADMIN_BOOTSTRAP.md).

## Architecture summary

The platform is a single FastAPI application (`app.main:app`) served by
Uvicorn, backed by PostgreSQL (multi-tenant via row-level security +
`tenant_transaction`) + Redis (session + rate-limit buckets). The production
image is built from `backend/Dockerfile` (base `python:3.12-slim-trixie`,
non-root `appuser` uid 10001, exposes 8000). See
[`docs/ARCHITECTURE.md`](ARCHITECTURE.md) for the layered module map + security
boundaries.

## Environments

| Env | Purpose | Host | DB | URL | Who deploys |
|---|---|---|---|---|---|
| DEV | local dev + feature branches | developer machine / CI runner | ephemeral Postgres in docker compose | `http://localhost:8000` | any contributor |
| REC | recette / staging | OVH Compute (Run.ai) | managed Postgres (OVH Managed Databases) | `https://rec.rights360.africa` | DSIG ops |
| PROD | production | OVH Compute (Run.ai) | managed Postgres (OVH Managed Databases, HA) | `https://rights360.africa` | DSIG ops |

## Configuration matrix (environment variables)

All secrets are provisioned by the runtime (OVH platform / docker compose
`secrets`), never baked into the image. The application reads them at startup
via `app.db.get_engine` + `app.startup_checks.validate_runtime` (which fails
fast on a missing/invalid MFA key).

| Variable | DEV | REC | PROD | Notes |
|---|---|---|---|---|
| `RUNTIME_DB_PASSWORD` | (compose) | managed | managed | Postgres password; KeyError → `/readyz` returns 503 |
| `MFA_ENCRYPTION_KEY` | dev key | managed | managed | Fernet key for MFA secret encryption; validated at startup |
| `RIGHTS360_DEV_BOOTSTRAP` | `1` (opt-in) | — | — | enables `bootstrap_seed` first-admin shortcut (DEV/REC only) |
| `RIGHTS360_BOOTSTRAP_EMAIL` | (DEV only) | — | — | first admin email for `bootstrap_seed` |
| `RIGHTS360_BOOTSTRAP_ORG_SLUG` | (DEV only) | — | — | first organization slug |
| `RIGHTS360_BOOTSTRAP_ORG_NAME` | (DEV only) | — | — | first organization display name |
| Redis URL | (compose) | managed | managed | session store + login_buckets |

**Never** commit a real value for any of these. The `scripts/secret_scan.py`
step in CI enforces this on `backend/app`.

## DEV deployment

```bash
# 1. build + start the full stack (ephemeral Postgres + API + Redis)
docker compose up -d --build

# 2. run Alembic migrations (idempotent)
docker compose exec api alembic upgrade head

# 3. seed the first admin (DEV/REC only — opt-in via env)
RIGHTS360_DEV_BOOTSTRAP=1 \
RIGHTS360_BOOTSTRAP_EMAIL=admin@example.invalid \
RIGHTS360_BOOTSTRAP_ORG_SLUG=dsig-dev \
RIGHTS360_BOOTSTRAP_ORG_NAME="DSIG Dev" \
docker compose exec api python -m app.bootstrap_seed

# 4. grant platform-admin access to that account (MFA enrolment required first)
docker compose exec api python -m app.bootstrap_platform_admin grant \
    --account-id <uuid> --organization-id <uuid>
```

Health checks: `http://localhost:8000/healthz` (liveness, no DB),
`http://localhost:8000/readyz` (readiness, checks DB). The portal is at
`/portal` (offline-capable PWA with a strict CSP).

## REC deployment

REC mirrors PROD configuration but on smaller instances + with seed data. The
deployment flow:

1. **Build** the image from `main` (after the docker CI job is green):
   `docker build -t rights360-africa:rec -f backend/Dockerfile backend/`.
2. **Push** to the OVH registry.
3. **Roll** the OVH Compute service to the new image.
4. **Migrate**: `alembic upgrade head` (run by the container entrypoint or
   manually via `docker compose exec api alembic upgrade head`).
5. **Smoke test**: hit `/healthz` + `/readyz` + run
   `backend/scripts/*_check.py` against the REC URL.
6. **Sign off**: DSIG ops confirms the recette scenario passes before promoting
   to PROD.

REC is also the environment for **load testing** (R8) + the **PRA dry-run** (R9).

## PROD deployment

PROD uses the same image as REC (promote, don't rebuild) + the managed
Postgres (HA) + Redis. The deployment is gated by:

1. The docker CI job on `main` is green (Trivy HIGH/CRITICAL scan with **zero
   derogations** — see [`.trivyignore`](../.trivyignore)).
2. The REC sign-off is recorded.
3. A tagged release (`git tag vMAJOR.MINOR.PATCH`) exists.

Roll flow:

1. Pull the tagged image from the OVH registry.
2. Run `alembic upgrade head` (forward-only; see Rollback below for the
   reverse).
3. Roll the OVH Compute service (blue/green: bring up the new version, drain
   the old).
4. Hit `/healthz` + `/readyz`; confirm 200 + `{"status":"ready"}`.
5. Watch the audit log for the first 15 minutes (`app.audit`) for unexpected
   privileged actions.

### First-admin bootstrap in PROD

PROD never uses `RIGHTS360_DEV_BOOTSTRAP`. The first admin is created
interactively via the CLI (see [`docs/ADMIN_BOOTSTRAP.md`](ADMIN_BOOTSTRAP.md)):

```bash
docker compose exec api python -m app.bootstrap_account \
    --email admin@rights360.africa \
    --organization rights360 \
    --name "Rights360 Africa"
# then enrol MFA on the account, then:
docker compose exec api python -m app.bootstrap_platform_admin grant \
    --account-id <uuid> --organization-id <uuid>
```

The platform-admin grant requires the target account to be an active
organization admin **with MFA enabled** (`bootstrap_platform_admin` enforces
this via the eligibility query).

## Rollback

Two rollback surfaces:

### Application rollback (image)

OVH Compute supports instant revert to the previous image tag. Revert the
service, confirm `/healthz` + `/readyz`. No data migration needed for a pure
image rollback (the schema is forward-compatible within a minor version).

### Schema rollback (Alembic)

If a migration is faulty, downgrade ONE revision only (never batch):

```bash
docker compose exec api alembic downgrade -1
```

Then revert the image to the matching tag. **Document the incident** in
`docs/CHANGELOG.md` + the ops log. A schema downgrade past a data-loss
boundary is destructive — escalate to DSIG ops before running it.

## Post-deployment verification checklist

- [ ] `/healthz` returns 200 + `{"status":"ok","service":"rights360-api"}`.
- [ ] `/readyz` returns 200 + `{"status":"ready"}` (DB reachable).
- [ ] `/portal` loads with the strict CSP headers (no `default-src *`).
- [ ] Login rate limiting works (429 after 10 failed attempts on one account).
- [ ] MFA enrolment + login flow completes end-to-end.
- [ ] The audit log records privileged actions (grant/revoke platform admin).
- [ ] Trivy scan of the deployed image: zero HIGH/CRITICAL.
