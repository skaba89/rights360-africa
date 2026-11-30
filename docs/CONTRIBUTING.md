# Contributing — Rights360 Africa

Thank you for contributing to Rights360 Africa, the multi-tenant SaaS platform
for collective rights management operated by DataSphere Innovation Guinée (DSIG).
This guide covers the development workflow, commit conventions, PR process, and
the CI gates every change must pass.

## Development setup

### Prerequisites

- Docker + Docker Compose (for the full stack + integration tests).
- Python 3.12 (for local pure-unit-test runs without Docker).
- `git` + a GitHub account with push access to `skaba89/rights360-africa`.

### Local pure-unit-test loop (fast, no Docker)

```bash
cd backend
python -m pip install -r requirements-dev.txt
python -m pytest tests/ -q
python -m pytest tests/ --cov=app --cov-report=term-missing
```

The pure unit tests run in under a minute and never touch a database. See
[`docs/TESTING.md`](TESTING.md) for the full two-tier strategy (pure unit vs
integration/E2E).

### Full stack (DEV)

```bash
docker compose up -d --build
# seed a local admin (DEV only)
RIGHTS360_DEV_BOOTSTRAP=1 \
RIGHTS360_BOOTSTRAP_EMAIL=admin@example.invalid \
RIGHTS360_BOOTSTRAP_ORG_SLUG=dsig-dev \
RIGHTS360_BOOTSTRAP_ORG_NAME="DSIG Dev" \
docker compose exec api python -m app.bootstrap_seed
```

The API is served on `http://localhost:8000` (`/healthz`, `/readyz`, `/portal`).

## Branch + PR workflow

1. **Branch from `main`** with a descriptive prefix:
   - `fix/p3<letter>-<topic>` — bug fix or test lot (Phase 3 coverage).
   - `docs/p19-<topic>` — documentation.
   - `chore/p19-<topic>` — tooling / CI / dev scripts.
   - `fix(ci)-<topic>` — CI workflow changes.
   - `dependabot/...` — automated dependency bumps (managed by Dependabot).
2. **Keep branches focused + disjoint.** One concern per PR. When running
   several PRs in parallel, ensure they touch **disjoint files** so they merge
   without conflicts (e.g. one PR per `test_<module>.py`, avoid touching
   `requirements.txt` concurrently with Dependabot bumps).
3. **Open a PR** against `main` with a body that lists what changed + the CI
   run numbers.
4. **CI must be green** on both jobs (see below) before merge.
5. **Squash-merge** to keep the history linear. The squash title becomes the
   commit subject on `main`.

## Commit message conventions

Use Conventional Commits prefixes:

| Prefix | Use |
|---|---|
| `feat(<scope>):` | new feature |
| `fix(<scope>):` | bug fix |
| `test(<scope>):` | test additions (no app code change) |
| `refactor(<scope>):` | code refactor with no behavior change |
| `docs(<scope>):` | documentation only |
| `chore(<scope>):` | tooling, CI, deps |
| `perf(<scope>):` | performance improvement |

The `<scope>` is typically the phase + module, e.g. `test(p3j):` for Phase 3j
(db tests), `docs(p19):` for Phase 19 (docs). The squash-merge appends the PR
number: `test(p3j): unit tests for app.db get_engine configuration (no DB) (#93)`.

The body should explain **what** + **why** (not just the diff). For tests,
list the cases covered. For refactors, state that behavior is preserved.

## CI gates

Every PR runs `.github/workflows/ci.yml` with two jobs:

### api job (`timeout-minutes: 10`, ~1 min)

Fast feedback gate. Fails the PR in under a minute if any of these break:

1. `pip install -r requirements-dev.txt`
2. `python scripts/secret_scan.py backend/app` — DevSecOps secret scan.
3. `bandit -r app -ll` — SAST, HIGH severity gate.
4. `python -m pytest tests/` — pure unit tests (no DB).

### docker job (`timeout-minutes: 20`, ~15 min)

End-to-end qualification. Builds the production image + runs the full stack:

1. Build `backend/Dockerfile` (python:3.12-slim).
2. `trivy image --severity HIGH,CRITICAL` — SCA scan (gate).
3. `docker compose` up (ephemeral Postgres + API + Redis).
4. Alembic migrations.
5. ~30 module integration checks (`backend/scripts/*_check.py`).
6. Browser E2E (Playwright: offline qualif, authenticated business flow, MFA enrol).

The 20-min timeout (PR #83) gives a 5-min safety margin over the observed
~15-min runtime. **Do not cancel a docker run** — let it complete.

## Writing tests

- **One `test_<module>.py` per `backend/app/<module>.py`.**
- **Pure unit tests** (no DB) go in `backend/tests/` + run in the api job. Use
  `monkeypatch` for env vars, clear `lru_cache` between tests, mock DB
  boundaries (`psycopg.connect`, `tenant_transaction`, `get_engine`). Run
  async functions with `asyncio.new_event_loop().run_until_complete()` — do
  **not** add `pytest-asyncio` as a dependency.
- **Integration checks** (need the full stack) go in `backend/scripts/*_check.py`
  + run in the docker job. They hit the live API over HTTP.
- Class-based grouping (`TestXxx`) by concern; one assertion concept per test;
  descriptive names (`test_rejects_too_short`, not `test1`).
- See [`docs/TESTING.md`](TESTING.md) for patterns + the coverage target.

## Code style

- Python 3.12, SQLAlchemy 2.0 (`Mapped` annotations, `DeclarativeBase`).
- FastAPI routers with `prefix="/api/v1/<module>"` + `tags=["<module>"]`.
- Tenant isolation via `tenant_transaction(org)` + RLS — never write a query
  that omits the `organization_id` filter.
- RBAC via `require_permission("<action>")` dependency on every route.
- No `print()` in app code (use `audit()` for privileged actions). `print` is
  OK in CLI bootstrap scripts + integration check scripts.
- Argparse CLIs: validate input with extracted pure helpers (testable) + call
  `parser.error()` on invalid input (exit code 2).

## Updating dependencies

- Dependabot opens PRs for `requirements.txt` + GitHub Actions bumps.
- **Major bumps** (e.g. pytest-cov 5→7) need manual verification: check that
  the CI coverage flags (`--cov-fail-under`, `--cov-report`) still behave the
  same. Merge on a dedicated branch after confirming the api job passes.
- Never commit credentials or tokens. The `secret_scan.py` step enforces this.

## Questions

- Architecture: [`docs/ARCHITECTURE.md`](ARCHITECTURE.md).
- Testing strategy: [`docs/TESTING.md`](TESTING.md).
- Roadmap: [`docs/ROADMAP_99.md`](ROADMAP_99.md).
- Release criteria: [`docs/RELEASE_READINESS.md`](RELEASE_READINESS.md).
