# Testing strategy — Rights360 Africa

This document describes how the Rights360 Africa backend is tested, how to run
the suites locally and in CI, and the boundary between **pure unit tests**
(api job) and **integration / E2E tests** (docker job).

## Two test tiers

| Tier | Where it runs | DB? | Runtime | Files |
|---|---|---|---|---|
| **Unit (pure)** | `api` job in `.github/workflows/ci.yml` | No | < 1 min | `backend/tests/test_*.py` for models, validation, config |
| **Integration + E2E** | `docker` job in CI | Yes (ephemeral Postgres) | ~15 min | `backend/scripts/*_check.py`, browser E2E steps |

The split exists so that fast feedback (syntax, type, validation, schema
metadata) arrives in under a minute, while the slow end-to-end qualification
(docker compose, migrations, 30+ module integration checks, browser E2E) runs
once per PR in the docker job.

## Pure unit tests (api job)

Pure tests **never touch a database**. They cover:

- **Pydantic model validation** — field constraints, enums, `extra="forbid"`,
  length boundaries. Examples: `test_field_mobile.py`, `test_media_intelligence.py`.
- **ORM metadata** — `Base` is `DeclarativeBase`, `__tablename__` uniqueness,
  column types, PK / FK / unique / check constraints, server defaults, all via
  `Base.metadata` introspection. Example: `test_models.py`.
- **Input-gate validators** — content-type / size gates (`test_acoustic_api.py`),
  query-param kind validation (`test_search.py`).
- **Configuration / startup** — engine URL + credentials + options
  (`test_db.py`), MFA encryption key validation (`test_startup_checks.py`).
- **Bootstrap validation** — email / password / slug / name gates + env-var
  opt-in guards (`test_bootstrap_seed.py`, `test_provision_runtime.py`).

### Patterns

- **Env vars** are controlled with pytest's `monkeypatch` (set / delenv), never
  by mutating `os.environ` directly.
- **lru_cache** is cleared between tests: `get_engine.cache_clear()` in an
  autouse fixture.
- **Async functions** are run with `asyncio.new_event_loop().run_until_complete()`
  — the project does **not** depend on `pytest-asyncio` (keep it out of
  `requirements-dev.txt`).
- **DB-dependent code paths** are tested by mocking the boundary: `psycopg.connect`
  (`test_provision_runtime.py`), `tenant_transaction` (`test_search.py`),
  `get_engine` (`test_bootstrap_seed.py`). The mocks are minimal context managers
  that record calls so assertions can verify the SQL issued.

### Running locally

```bash
cd backend
python -m pip install -r requirements-dev.txt
python -m pytest tests/ -q
# with coverage
python -m pytest tests/ --cov=app --cov-report=term-missing
```

The api job runs `python scripts/secret_scan.py backend/app` (DevSecOps) +
`bandit -r app -ll` (SAST, HIGH severity gate) + `pytest` before any docker
step, so a pure test failure fails the PR in under a minute.

## Integration + E2E tests (docker job)

The docker job builds the production image, starts an ephemeral Postgres +
API + Redis stack via `docker compose`, runs migrations, and executes ~30
module-level integration check scripts (`backend/scripts/*_check.py`) followed
by browser E2E steps (Playwright). See `.github/workflows/ci.yml` (docker job,
`timeout-minutes: 20`).

These tests are **not** run from `pytest`; they are standalone Python scripts
that hit the live API over HTTP and assert on the JSON responses. They require
the full stack (DB, migrations, MFA key, module flags) and cannot run in the
api job.

## Coverage target

Phase 3 target: **50%** line coverage on `backend/app/` (palier 1), then **85%**
(palier 2). The pure unit tests above cover the validation + metadata surface
of every module that has a pure boundary; the remaining gap (DB-heavy route
handlers, setup scripts) is closed progressively by the integration scripts.

To check coverage locally:

```bash
cd backend
python -m pytest tests/ --cov=app --cov-report=term-missing --cov-fail-under=36
```

The `--cov-fail-under` threshold is bumped each time a coverage lot lands.

## Test file conventions

- One `test_<module>.py` per `backend/app/<module>.py`.
- Class-based grouping (`TestXxx`) by concern.
- One assertion concept per test; descriptive names (`test_rejects_too_short`,
  not `test1`).
- No network, no filesystem writes, no real DB — pure unit tests must be
  deterministic and parallel-safe.
