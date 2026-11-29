# Project Status — Rights360 Africa

**Éditeur:** DataSphere Innovation Guinée (DSIG). **Dépôt:** `skaba89/rights360-africa`.
**Branche:** `main`. **Migrations:** 41 (0001-0041). **Last updated:** 2026-11-29.

## Mission

Mener le projet Rights360 Africa (plateforme de gestion collective du droit
d'auteur pour les sociétés de gestion africaines) à un niveau de maturité 99:
audit du dépôt, correction des failles, durcissement SaaS, isolation tenant,
DevSecOps complet, couverture de tests progressive, qualification REC, puis
durcissement/complétion des modules cœur métier et industrialisation.

## Lots livrés (PRs vers main)

### Merged

| PR | Lot | Résumé |
|---|---|---|
| #59 | P1.1 — TOTP déterministe | Fix `step*30` (fenêtre courante) dans 14 tests intégration + 44 tests RBAC de non-régression |
| #60 | P1.2 — SaaS boundary | RLS restrictive `saas_plans` (mig 0041) + `create_plan` DSIG-only + `set_subscription` trialing-only + retrait `commerce:admin` |
| #61 | P2a — DevSecOps | Bandit SAST + pip-audit SCA + CycloneDX SBOM + Dependabot + bump cryptography/pytest |
| #62 | P2b — BOLA/IDOR | Tests négatifs BOLA/IDOR OWASP A01 (cross-tenant isolation vérifiée) |
| #72 | P3a — Coverage | Tests unitaires module_access + organization + documents |
| #63-#70 | Dependabot | bumps uvicorn, argon2-cffi, upload-artifact, setup-python, psycopg, fastapi-0.165 |

### Open (green, ready to merge)

| PR | Lot | CI |
|---|---|---|
| #74 | P3c — cryptography 50.0.2 + pip-audit ZÉRO dérogation | #254 ✅ |
| #75 | P4 — REC/PROD compose config validation | #258 ✅ |
| #76 | P3d — tests invitations/member_invitations/members/tenant | #260 ✅ |
| #77 | P3e — tests notifications + storage (Fernet + HMAC presign) | #262 ✅ |

### Closed (superseded)

| PR | Raison |
|---|---|
| #73 | Superseded par #74 (contient son commit + retire les 4 ignores restants) |

## Causes racines corrigées

- **TOTP flakiness (PR #59):** `(step-1)*30` (fenêtre précédente) → 2 fenêtres
  derrière si le round-trip HTTP croise une limite de 30s → `matching_step` (±1)
  rejette → "Invalid credentials or session". Fix: `step*30` (fenêtre courante).
- **SaaS boundary (PR #60):** `commerce:admin` accordé à l'admin d'institution →
  modification catalogue global + auto-abonnement payant possibles. Fix: RBAC +
  endpoint DSIG-only + RLS restrictive (mig 0041).
- **BOLA/IDOR (PR #62):** protection structurelle `tenant_transaction` + RLS.
  Test prouve: A ne lit pas B par ID (404), ne référence pas B's artist comme FK (404).
- **CVEs (PR #74):** FastAPI 0.165 (Dependabot) a résolu tous les CVEs starlette;
  cryptography 50.0.2 a résolu les 4 CVEs restants → pip-audit gate sans dérogation.

## Couverture de tests

- **40+ fichiers** `test_*.py` (unitaires + intégration).
- **Modules couverts cette mission:** module_access, organization, documents,
  invitations, member_invitations, members, tenant, notifications, storage.
- **Modules sans tests (restants):** acoustic_api, field_mobile, media_intelligence,
  search, models, bootstrap_account, bootstrap_platform_admin, bootstrap_seed,
  provision_runtime.
- **Palier 50%:** en approche (7 des 8 modules sans tests sont maintenant couverts).

## Lots restants (par priorité)

1. **Phase 16 — E2E recette:** scénario institutionnel bout-en-bout (26 étapes)
   + 2e tenant isolation. Critère de validation final.
2. **Phase 3 — Coverage 85%:** tests pour les 9 modules restants + tests
   approfondis auth/mfa/billing/finance.
3. **S12 — Image scan (trivy):** scanner l'image Docker built pour les CVEs.
4. **Phase 15 — Benchmark concurrentiel:** étude sourcée (WIPO Connect, CISAC,
   BMAT, Soundmouse, Music Reports, Curve, Vistex).
5. **R8/R9 — Load test + PRA dry-run** sur REC.
6. **Phases 5-14 — Durcissement cœur métier:** features déjà construites,
   durcissement/complétion par module (banques/MoMo, GED, terrain, media IA,
   DW/BI, UX, interop).

## Fichiers de suivi (mission §19)

- `docs/SECURITY.md` — OWASP Top 10 posture (mis à jour cette mission).
- `docs/RELEASE_READINESS.md` — checklist go/no-go release (créé cette mission).
- `docs/PROJECT_STATUS.md` — ce document (créé cette mission).
- `docs/FEATURE_MATRIX.md` — matrice de complétion features (créé cette mission).
- `docs/ROADMAP_99.md` — roadmap 99 étapes (à créer).
- `docs/COMPETITIVE_BENCHMARK.md` — benchmark concurrentiel (à créer, Phase 15).
