# Feature Matrix — Rights360 Africa

État de complétion des fonctionnalités par phase. **Légende:** ✅ livré + testé |
🟡 livré (durcissement/complétion en cours) | ✗ non livré.

Last updated: 2026-11-29.

## Phase 0 — Socle technique

| Feature | Statut | Détail |
|---|---|---|
| API FastAPI + health `/readyz` | ✅ | `app/main.py` |
| Conteneur non-root | ✅ | `Dockerfile`, `compose.yaml` |
| CI GitHub Actions (api + docker) | ✅ | `.github/workflows/ci.yml` |
| Conventions + structure | ✅ | `AGENTS.md`, `README.md` |

## Phase 1 — SaaS / Identité

| Feature | Statut | Détail |
|---|---|---|
| PostgreSQL + migrations Alembic (41) | ✅ | `migrations/` |
| Inscription institution + admin MFA | ✅ | `invitations.py`, `mfa.py` |
| RBAC 5 rôles + `require_permission` | ✅ | `permissions.py` |
| RLS tenant isolation | ✅ | mig 0001-0041, `FORCE RLS` |
| RLS `saas_plans` (DSIG-only, trialing-only) | ✅ | PR #60, mig 0041 |
| MFA TOTP anti-replay (déterministe) | ✅ | PR #59 `step*30` |
| Codes de récupération MFA (hashés) | ✅ | `mfa.py` |
| Rate limiting auth (`login_buckets`) | ✅ | `login_limits.py` |
| Portail frontend (CSP strict) | ✅ | `portal.html` |
| Cap sessions concurrentes | 🟡 | integration tests; live enforcement pending |

## Phase 2 — Droits / Cœur métier

| Feature | Statut | Détail |
|---|---|---|
| Adhérents (artists) + ayants droit | ✅ | `artists.py`, `rights_shares.py` |
| Œuvres (works) | ✅ | `works.py` |
| Contrats / parts de droits | ✅ | `rights_shares.py` |
| Licences d'exploitation | ✅ | `exploitation.py` |
| Barèmes versionnés (tariffs) | ✅ | `tariffs.py` |
| Gating par module (`require_enabled_module`) | ✅ | `module_access.py` |

## Phase 3 — Finances

| Feature | Statut | Détail |
|---|---|---|
| Factures (invoices) | ✅ | `billing.py` |
| Encaissements (receipts) | ✅ | `billing.py` |
| Répartition reproductible (royalty distribution) | ✅ | `distribution.py` |
| Comptabilité SYSPOA (chart-of-accounts, journals) | ✅ | `finance.py` |
| Rapprochement + validations | 🟡 | `finance.py` (durcissement) |

## Phase 4 — Terrain

| Feature | Statut | Détail |
|---|---|---|
| PWA (offline-first) | ✅ | `field.py`, `offline.py` |
| Inspections / visites de terrain | ✅ | `field.py` |
| GPS opt-in (`field_gps_tracking_enabled`) | ✅ | flag DSIG default false |
| Synchronisation + conflits (payload_hash) | ✅ | `offline.py` |

## Phase 5 — Data & Médias

| Feature | Statut | Détail |
|---|---|---|
| Data warehouse + BI | ✅ | `dw.py`, `analytics.py` |
| Empreintes audio (acoustic) opt-in | ✅ | `acoustic_api.py`, `media_intelligence.py` |
| Revue humaine (media review) | ✅ | `media.py` |
| Qualité données | 🟡 | `analytics.py` (durcissement) |

## Phase 6 — Intégrations

| Feature | Statut | Détail |
|---|---|---|
| WIPO Connect (opt-in) | 🟡 | `interop.py` (stub `skipped` until `interop_partner_access_enabled`) |
| Paiements (banques + Mobile Money) | 🟡 | `payments.py` (sandbox; partenaires à activer) |
| Payouts | ✅ | `payouts.py` |
| Webhooks | 🟡 | unsigned (HMAC pending) |

## Phase 7 — Industrialisation

| Feature | Statut | Détail |
|---|---|---|
| Tests unitaires (40+ fichiers) | ✅ | `tests/test_*.py` |
| Tests intégration (RBAC, MFA, commerce, saas_security, bola_idor, session) | ✅ | `tests/*_integration.py` |
| DevSecOps (Bandit, pip-audit ZÉRO dérogation, SBOM, Dependabot) | ✅ | PR #61 + #74 |
| Backup + restore (PRA) | ✅ | `docs/PRA.md` |
| Compose config validation (REC + PROD) | ✅ | PR #75 |
| E2E recette (26 étapes) | ✗ | pending (Phase 16) |
| Load test | ✗ | pending |
| Image scan (trivy) | ✗ | pending |
| Penetration test (external) | ✗ | pending |

## Modules sans tests unitaires (couverture gap)

| Module | Statut | Plan |
|---|---|---|
| module_access | ✅ couvert (PR #72) | — |
| organization | ✅ couvert (PR #72) | — |
| documents | ✅ couvert (PR #72) | — |
| invitations | ✅ couvert (PR #76) | — |
| member_invitations | ✅ couvert (PR #76) | — |
| members | ✅ couvert (PR #76) | — |
| tenant | ✅ couvert (PR #76) | — |
| notifications | ✅ couvert (PR #77) | — |
| storage | ✅ couvert (PR #77) | — |
| acoustic_api | ✗ | à tester |
| field_mobile | ✗ | à tester |
| media_intelligence | ✗ | à tester |
| search | ✗ | à tester |
| models | ✗ | à tester (ORM, partiel) |
| bootstrap_* | ✗ | à tester (setup scripts) |
| provision_runtime | ✗ | à tester |
