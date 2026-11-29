# Security — OWASP Top 10 posture (Rights360 Africa)

**Status: NOT declared invulnerable.** This document maps the OWASP Top 10
(2021) controls implemented vs. pending. It is a living document updated as the
DevSecOps program matures. The aggregated posture is also exposed at
`GET /api/v1/security/posture` (`declared_invulnerable: false`).

## OWASP Top 10 (2021) — implemented vs. pending

| # | Category | Implemented | Pending |
|---|---|---|---|
| A01 | Broken Access Control | RLS tenant isolation, RBAC (5 roles), `require_permission` gate on every route, MFA-required-for-admin, platform-admin separate token, **BOLA/IDOR negative integration tests (PR #62)**, **SaaS boundary hardening — DSIG-only catalog + trialing-only subscription + RLS on `saas_plans` (PR #60, mig 0041)** | Cap sessions concurrentes (live enforcement), external penetration test |
| A02 | Cryptographic Failures | argon2id password hashing, TOTP anti-replay, recovery codes hashed, `ip_hash` sha256 (no raw IP stored), HTTPS enforced by CSP upgrade-insecure-requests, **cryptography 50.0.2 (CVEs resolved), pip-audit gate with ZERO derogations (PR #74)** | HMAC webhook signing, automated secret rotation, key backup (vault) |
| A03 | Injection | Parameterized SQL everywhere (sqlalchemy `text` with bind params), no string interpolation in queries, RLS context | Negative SQLi browser tests (automated) |
| A04 | Insecure Design | Threat-model per phase (DSIG flags: `*_auto_billing_enabled`, `field_offline_auth_enabled`, `field_gps_tracking_enabled`, `media_auto_billing_enabled`, `dw_auto_refresh_enabled`, `interop_partner_access_enabled` all default false) | Formal threat-model document, rate-limit per-endpoint tuning |
| A05 | Security Misconfiguration | CSP strict (no 'unsafe-inline'), frame-ancestors 'none', no-store cache headers, `compose.*.yaml` hardening, RLS forced, **CI validates compose configs + port bindings REC/PROD (PR #75)** | Security headers audit (HSTS, X-Content-Type-Options), image scan (trivy) |
| A06 | Vulnerable & Outdated Components | SBOM table (`sbom_components`) + **CycloneDX SBOM artifact in CI (PR #61)**, vulnerability findings feed (`vulnerability_findings`), **pip-audit SCA gate with zero derogations (PR #61 + #74)**, **Dependabot auto-update (active)**, **Bandit SAST HIGH-severity gate (PR #61)** | Image scan (trivy/grype on Docker image), SBOM signature (sigstore) |
| A07 | Identification & Auth Failures | argon2 + timing-safe compare, rate limiting (`login_buckets`), MFA (TOTP, deterministic `step*30` window PR #59), recovery hashed, anti-enumeration (generic errors), **MFA key validation at startup (`startup_checks.validate_runtime`)** | Cap sessions concurrentes, MFA key validation at startup |
| A08 | Software & Data Integrity Failures | Migration linear (down_revision chain), audit_events tamper-evident ledger, payload_hash idempotence (field visits, payouts) | SBOM signature (sigstore), dependency pinning verification |
| A09 | Security Logging & Monitoring | `audit_events` (all mutations), `security_events` (security-specific, ip_hash), session diagnostics | SIEM integration, alerting on `security_events` severity high/critical |
| A10 | Server-Side Request Forgery | No outbound HTTP from app (partner/webhook delivery is stub `skipped` until `interop_partner_access_enabled`) | SSRF negative tests when partner connectors go live |

## Verified controls (automated)

- argon2id password hashing (`auth.py`)
- TOTP MFA anti-replay + deterministic `step*30` window (`mfa.py`, PR #59)
- Rate limiting on auth (`login_limits.py`)
- RLS tenant isolation (all org-scoped tables, `FORCE ROW LEVEL SECURITY`)
- RLS on `saas_plans` (DSIG-only catalog, trialing-only subscription, mig 0041, PR #60)
- CSP strict portal (`portal.html`, no 'unsafe-inline', frame-ancestors 'none')
- Audit events on all mutations (`exploitation.audit`)
- Parameterized SQL (no string interpolation in queries)
- DevSecOps secret scan in CI (`scripts/secret_scan.py`)
- Bandit SAST HIGH-severity gate in CI (PR #61)
- pip-audit SCA gate with ZERO `--ignore-vuln` derogations (PR #61 + #74)
- CycloneDX SBOM artifact in CI (PR #61)
- Dependabot dependency auto-update (active)
- BOLA/IDOR negative integration tests — cross-tenant isolation verified (PR #62)
- REC/PROD compose config + port-binding validation in CI (PR #75)

## Pending (explicitly NOT done)

- Container image scan (trivy/grype on the built Docker image)
- Penetration test (external)
- HMAC webhook signing (phase 10 webhooks unsigned until `interop_partner_access_enabled`)
- Automated secret rotation (vault integration)
- Negative browser tests for SQLi/XSS/CSRF (automated, beyond the integration-level BOLA/IDOR tests)
- SBOM signature (sigstore)
- SIEM integration + alerting on `security_events` severity high/critical
- Cap sessions concurrentes (live enforcement, beyond the existing session cap integration tests)

## Incident response

Security events are logged to `security_events` (severity info→critical). The
`/api/v1/security/posture` endpoint exposes `security_events_24h` count. High/
critical events should trigger manual review until SIEM alerting is in place.

## Disclosure

This document does not claim the system is invulnerable. It documents the
current posture honestly. Any security finding should be recorded in
`vulnerability_findings` + tracked to resolution.
