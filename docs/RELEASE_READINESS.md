# Release Readiness — Rights360 Africa

**Status: NOT release-ready for production.** This document is the go/no-go
checklist for a first production release on the REC environment. It is a living
document updated as the maturity program progresses. The aggregated posture is
also exposed at `GET /api/v1/security/posture` (`declared_invulnerable: false`).

Last updated: 2026-11-29.

## Release criteria checklist

### Security (blocker if any ✗)

| # | Criterion | Status | Evidence |
|---|---|---|---|
| S1 | RBAC on every route (`require_permission`) | ✅ | `permissions.py`, 5 roles, integration tests |
| S2 | RLS tenant isolation (all org-scoped tables) | ✅ | mig 0001-0041, `FORCE ROW LEVEL SECURITY` |
| S3 | MFA required for admin + TOTP anti-replay | ✅ | `mfa.py`, PR #59 deterministic window |
| S4 | SaaS commercial boundary (DSIG-only catalog, trialing-only sub) | ✅ | PR #60, mig 0041 RLS on `saas_plans` |
| S5 | BOLA/IDOR cross-tenant isolation verified | ✅ | PR #62 negative integration tests |
| S6 | SAST gate in CI (Bandit, HIGH severity) | ✅ | PR #61 |
| S7 | SCA gate in CI (pip-audit, zero derogations) | ✅ | PR #61 + #74 (cryptography 50.0.2) |
| S8 | SBOM artifact (CycloneDX) | ✅ | PR #61 |
| S9 | Dependabot auto-update | ✅ | active (PRs #63-#70 merged) |
| S10 | Secret scan in CI | ✅ | `scripts/secret_scan.py` |
| S11 | MFA key validation at startup | ✅ | `startup_checks.validate_runtime` |
| S12 | Container image scan (trivy/grype) | ✗ | pending |
| S13 | External penetration test | ✗ | pending |
| S14 | HMAC webhook signing | ✗ | pending (phase 10 webhooks unsigned) |
| S15 | SIEM integration + alerting | ✗ | pending |

### Reliability (blocker if any ✗)

| # | Criterion | Status | Evidence |
|---|---|---|---|
| R1 | CI green on main (api + docker jobs) | ✅ | all merged PRs green |
| R2 | Compose config validation (REC + PROD) | ✅ | PR #75 |
| R3 | Backup + restore procedure | ✅ | `docs/PRA.md`, scripts |
| R4 | Health endpoint (`/readyz`) + Docker healthcheck | ✅ | `compose.yaml` |
| R5 | Session cap integration test | ✅ | `tests/session_integration.py` |
| R6 | TOTP flakiness resolved (deterministic window) | ✅ | PR #59 |
| R7 | E2E recette scenario (institutional, 26 steps) | ✗ | pending (Phase 16) |
| R8 | Load test | ✗ | pending |
| R9 | PRA dry-run (restore from backup on REC) | ✗ | pending |

### Functional coverage

| # | Criterion | Status | Evidence |
|---|---|---|---|
| F1 | Phase 1 SaaS (identity, MFA, RBAC, RLS) | ✅ | `docs/SAAS.md`, `MFA.md`, `RBAC.md` |
| F2 | Phase 2 droits (artists, works, rights, licenses, tariffs) | ✅ | `docs/ARTIST_REGISTRY.md` etc. |
| F3 | Phase 3 finances (invoices, receipts, distribution SYSPOA) | ✅ | `docs/FINANCE_SYSCOHADA.md`, `ROYALTY_DISTRIBUTION.md` |
| F4 | Phase 4 terrain (PWA, inspections, offline, GPS opt-in) | ✅ | `docs/FIELD.md`, `OFFLINE.md` |
| F5 | Phase 5 data/médias (BI, acoustic fingerprints opt-in) | ✅ | `docs/DW.md`, `ACOUSTIC.md`, `MEDIA_INTELLIGENCE.md` |
| F6 | Phase 6 intégrations (WIPO Connect, payments — opt-in) | ✅ | `docs/INTEROP.md`, `PAYMENTS.md` |
| F7 | Phase 7 industrialisation (tests, security, backup, recette) | 🟡 partial — security + tests done; load test + E2E recette pending |

### Test coverage

| # | Criterion | Status | Evidence |
|---|---|---|---|
| T1 | Unit tests for Pydantic models + pure modules | ✅ | `test_*.py` (40+ files) |
| T2 | Integration tests (RBAC, MFA, commerce, saas_security, bola_idor, session) | ✅ | `tests/*_integration.py` |
| T3 | Coverage ≥ 50% | 🟡 approaching — 8 modules had no tests (7 now covered: module_access/organization/documents/invitations/member_invitations/members/tenant/notifications/storage); remaining: acoustic_api/field_mobile/media_intelligence/search/models/bootstrap_*/provision_runtime |
| T4 | Coverage ≥ 85% | ✗ | pending |

## Go/no-go decision

**NOT GO for production.** Remaining blockers (in priority order):

1. **R7** — E2E recette scenario (Phase 16): the full institutional business flow
   must be validated end-to-end on REC before any production cut-over.
2. **S12** — Container image scan (trivy): the built Docker image must be scanned
   for known CVEs before deploy.
3. **T3/T4** — Coverage ≥ 50% then ≥ 85%: 8 modules still without unit tests.
4. **R8/R9** — Load test + PRA dry-run on REC.
5. **S13** — External penetration test (recommended before production).

Items S14 (HMAC webhooks) + S15 (SIEM) are acceptable for a first REC release
with webhooks disabled (`interop_partner_access_enabled=false`) + manual
`security_events` review, but must be tracked.

## REC environment qualification

The REC environment (`compose.rec.yaml`, port 8501) is qualified by:
- CI step validating `docker compose config` for base + REC + PROD (PR #75).
- Port binding verification: REC=8501, PROD=8502, DEV=8500.
- Backup/restore procedure documented in `docs/PRA.md`.

A full REC deploy + E2E recette run (R7) is the final qualification step.
