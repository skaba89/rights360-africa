# Changelog — Rights360 Africa

All notable changes to the Rights360 Africa platform are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Dates are UTC. Commit SHAs reference `skaba89/rights360-africa` on `main`.

## [Unreleased] — 2026-11-30

### Added — Phase 20 (ops docs + SCA hardening + dev tooling + coverage)
- `scripts/local_lint.sh` — local SAST + secret-scan gate mirroring the CI api
  job (AST syntax check on `backend/app/*.py`, `scripts/secret_scan.py`, Bandit
  `-ll` HIGH gate). Auto-installs Bandit from `requirements-dev.txt` if missing.
  Complements `scripts/local_coverage.sh` for a full local pre-push loop. (#104,
  `c3e2f96`)
- `backend/tests/test_login_limits.py` — deepened from a 7-line smoke test to
  full coverage of the login rate-limit gate: `bucket_key` (pure sha256 — kind
  prefix literal, determinism, length ≤80, no plaintext, edge cases empty/
  unicode/long) + `reserve_login` (mocked `get_engine` — peer limit 100 /
  account limit 10, 429 + `Retry-After: 60` + `Cache-Control: no-store`, SQL
  upsert, email normalized before hashing). Pure (no DB). (#105, `c6aed09`)
- `docs/DEPLOYMENT.md` — DEV/REC/PROD deployment guide: environment matrix,
  configuration variables (`RUNTIME_DB_PASSWORD`, `MFA_ENCRYPTION_KEY`,
  `RIGHTS360_DEV_BOOTSTRAP`), DEV/REC/PROD roll flows, first-admin bootstrap
  (interactive `bootstrap_account` in PROD), rollback (image revert + Alembic
  `downgrade -1`), post-deployment verification checklist. Cross-links to
  OPERATIONS.md, OVH.md, ADMIN_BOOTSTRAP.md, ARCHITECTURE.md. (#106, `328c6a1`)
- `docs/RUNBOOK.md` — incident-response runbook: severity SEV1-4, escalation
  (regulator notification under Loi guinéenne n°042/2024 for personal-data
  breach), 5 common incidents (DB `/readyz` 503, login rate-limit storm, MFA
  key rotation, new Trivy CVE, suspected tenant data leak), blameless
  post-mortem template, customer-facing communication template. (#107,
  `b077ef3`)

### Changed — Phase 20 (SCA: base image + zero derogations)
- `backend/Dockerfile` — base image bumped from `python:3.12-slim` (Debian 12
  /bookworm) to `python:3.12-slim-trixie` (Debian 13/trixie). Added an
  `apt-get install --only-upgrade libzstd1` step that pulls the fixed
  `1.5.7+dfsg-1+deb13u1` from the Debian 13 security repo. The trixie base
  image alone still ships the vulnerable `1.5.7+dfsg-1`; the apt-upgrade step
  is what actually patches CVE-2026-124851 (HIGH, Information Disclosure via
  Uninitialized memory). `.trivyignore` is now at **ZERO derogations** — the
  Trivy HIGH/CRITICAL gate scans a trixie image with no tracked exceptions.
  (#108, `fda165c`; first attempt `#358` failed the Trivy gate, fixed in
  `#368`)

### Added — Phase 3g-i coverage (unit tests, pure, no DB)
- `backend/tests/test_models.py` — SQLAlchemy ORM metadata introspection for
  the 104-class schema: `Base` is `DeclarativeBase`, ≥90 tables loaded,
  `Organization` (slug unique, active server_default true), `TenantModule`
  (composite PK, enabled server_default false, org FK), `Account` (email
  unique), `Membership` (role `CheckConstraint` admin/manager/auditor/artist),
  `AuthSession` (token_hash PK + composite FK `ondelete CASCADE`), `AuditEvent`
  (`details` JSONB), `AccountMFA` (account_id PK + CASCADE FK). All
  `__tablename__` distinct.
- `backend/tests/test_acoustic_api.py` — async `read_audio` input-gate
  validation via a `MockRequest`: content-type 415 (missing / `audio/mpeg` /
  `application/json`; accepts `audio/wav` + `audio/wav; charset=binary`),
  size 413 (single chunk > `MAX_BYTES`, two-chunk overflow; accepts exactly
  `MAX_BYTES`, empty stream, multi-chunk concatenation). Constants
  `METHOD == "spectral-goertzel-v1"` + `MAX_BYTES` range. Uses
  `asyncio.new_event_loop().run_until_complete()` (no `pytest-asyncio`
  dependency).
- `backend/tests/test_startup_checks.py` — `validate_mfa_encryption_key` +
  `validate_runtime`: `SystemExit` when `MFA_ENCRYPTION_KEY` missing / empty /
  invalid Fernet key / wrong length; accepts `Fernet.generate_key()`;
  `validate_runtime` delegates. Uses `monkeypatch`.

### Added — Phase 19 tracking
- `docs/CHANGELOG.md` — this file.

## [0.9.0] — 2026-11-29

### Fixed — CI reliability
- **ci.yml docker job `timeout-minutes: 15 -> 20`** (PR #83, `fa47652`). Root
  cause of recurring PR check `cancelled` failures: the docker job runs 38
  integration + E2E steps that consistently take ~15 min. With `timeout-minutes:
  15`, jobs finishing 1-2 sec over were marked `cancelled` by GitHub Actions
  even though all 38 steps completed successfully (verified on run #286: every
  step `success`, job conclusion `cancelled`, runtime 15:02). The 5-min margin
  fiabilises all future PRs.

### Changed — DevSecOps hygiene
- **`.trivyignore` cleanup** (PR #80, `9574070`). Removed the two obsolete
  cryptography CVE ignores (`CVE-2026-69247`, `CVE-2026-69249`) — cryptography
  was bumped 46.0.7 -> 50.0.2 by PR #74 (fix/p3c-crypto50), so the fix
  (50.0.0/49.0.0) is installed and the ignores are no longer needed. The trivy
  HIGH/CRITICAL gate now re-applies these CVEs (would fail on a regression to
  cryptography < 49.0.0). Only `libzstd1 CVE-2026-124851` remains (pending base
  image bump to Debian trixie — separate lot).

### Added — Phase 3f coverage
- `backend/tests/test_field_mobile.py` (PR #81, `f000465`) — Pydantic model
  validation for `MissionData` (title 1-200 + whitespace strip),
  `MissionStatusData` (status enum planned/active/completed/cancelled),
  `StopData` (sequence ≥ 1), `StopStatusData` (done/skipped), `DeviceData`
  (platform android/ios/web + device_label 1-120 + fingerprint required).
  `extra="forbid"` enforced on all.
- `backend/tests/test_media_intelligence.py` (PR #81, `f000465`) —
  `SourceData` (kind radio/tv/streaming + access_type official/scraped/partner
  + name 1-120), `AnomalyData` (kind duplicate/anomaly/missing/mismatch +
  detail ≤ 500), `ForecastData` (confidence 0.0-1.0 + forecast_amount ≥ 0 +
  model_version 1-40 + period required). Boundaries checked.

### Added — Phase 19 tracking
- `docs/ROADMAP_99.md` (PR #82, `5107bf3`) — 99-step operational roadmap
  organized by phase (0-7), each marked ✅ delivered+tested / 🟡 delivered+
  hardening / ✗ pending. Synthesis: 78 ✅, 9 🟡, 12 ✗ — 88% progression. The 12
  remaining steps concentrate on final recette (E2E, load test, PRA dry-run,
  pen-test) + 3 advanced hardening items (sigstore, SIEM, cap sessions live,
  HMAC webhooks).

### Added — Phase S12 trivy image scan
- `.trivyignore` with documented derogations (PR #79, `0baf2f6`). Each entry
  has a reason + removal condition. Goal: zero derogations.

## [0.8.0] — 2026-11-28

### Changed — Phase P3c cryptography bump
- `cryptography` 46.0.7 -> 50.0.2 (PR #74). Fixes CVE-2026-69247 (PKCS#7) +
  CVE-2026-69249 (Duplicate). Enabled the `.trivyignore` cleanup in 0.9.0.

## Migration notes

- **Operators**: regenerate `MFA_ENCRYPTION_KEY` if it is not a valid Fernet
  key — startup now fails fast with a clear message
  (`validate_mfa_encryption_key`).
- **CI**: no action required; the timeout bump is automatic.
