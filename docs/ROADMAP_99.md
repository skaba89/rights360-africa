# Roadmap 99 — Rights360 Africa

Roadmap opérationnelle en 99 étapes, organisée par phase (0-7). **Légende:**
✅ livré + testé | 🟡 livré (durcissement en cours) | ✗ non livré.

Last updated: 2026-11-29. main = `0baf2f6`.

## Phase 0 — Socle technique (7 étapes)

| # | Étape | Statut |
|---|---|---|
| 1 | API FastAPI + endpoint `/healthz` | ✅ |
| 2 | Endpoint `/readyz` (DB + migrations) | ✅ |
| 3 | Conteneur Docker non-root (UID 10001) | ✅ |
| 4 | Compose DEV (port 8500) + healthcheck | ✅ |
| 5 | CI GitHub Actions (api + docker jobs) | ✅ |
| 6 | Conventions (AGENTS.md, README.md) | ✅ |
| 7 | Requirements pinning (requirements.txt + requirements-dev.txt) | ✅ |

## Phase 1 — SaaS / Identité (13 étapes)

| # | Étape | Statut |
|---|---|---|
| 8 | PostgreSQL 16 + pool SQLAlchemy | ✅ |
| 9 | Alembic migrations (41, linéaires) | ✅ |
| 10 | Inscription institution (invitations) | ✅ |
| 11 | Admin MFA required (TOTP) | ✅ |
| 12 | RBAC 5 rôles + `require_permission` | ✅ |
| 13 | RLS tenant isolation (`FORCE ROW LEVEL SECURITY`) | ✅ |
| 14 | RLS `saas_plans` (DSIG-only catalog, trialing-only) | ✅ |
| 15 | TOTP anti-replay déterministe (`step*30`) | ✅ |
| 16 | Codes de récupération MFA (hashés) | ✅ |
| 17 | Rate limiting auth (`login_buckets`) | ✅ |
| 18 | Portail frontend (CSP strict, frame-ancestors none) | ✅ |
| 19 | MFA key validation au startup | ✅ |
| 20 | Cap sessions concurrentes (live enforcement) | 🟡 |

## Phase 2 — Droits / Cœur métier (15 étapes)

| # | Étape | Statut |
|---|---|---|
| 21 | Adhérents (artists) + CRUD | ✅ |
| 22 | Ayants droit (rights_shares) | ✅ |
| 23 | Œuvres (works) + ISBN/ISRC | ✅ |
| 24 | Contrats / parts de droits | ✅ |
| 25 | Licences d'exploitation (exploitation) | ✅ |
| 26 | Barèmes versionnés (tariffs) | ✅ |
| 27 | Gating par module (`require_enabled_module`) | ✅ |
| 28 | Audit events sur mutations (tamper-evident) | ✅ |
| 29 | payload_hash idempotence (visites, payouts) | ✅ |
| 30 | Tests intégration RBAC (44 cas) | ✅ |
| 31 | Tests intégration droits (legal, rights) | ✅ |
| 32 | Tests BOLA/IDOR cross-tenant | ✅ |
| 33 | Tests unitaires invitations/members/tenant | ✅ |
| 34 | Recherche globale (search) | ✅ |
| 35 | GED documents (storage Fernet + presign) | ✅ |

## Phase 3 — Finances (13 étapes)

| # | Étape | Statut |
|---|---|---|
| 36 | Factures (invoices) + séquences | ✅ |
| 37 | Encaissements (receipts) | ✅ |
| 38 | Répartition reproductible (royalty distribution) | ✅ |
| 39 | Comptabilité SYSPOA (chart-of-accounts) | ✅ |
| 40 | Journaux + écritures | ✅ |
| 41 | Rapprochement bancaire | 🟡 |
| 42 | Validations (multi-niveaux) | 🟡 |
| 43 | Tests intégration finance | ✅ |
| 44 | Tarifs billing (royalty_billing) | ✅ |
| 45 | Payouts + payload_hash | ✅ |
| 46 | Paiements sandbox (payments) | 🟡 |
| 47 | Mobile Money connector | 🟡 |
| 48 | Tests unitaires billing/finance approfondis | ✗ |

## Phase 4 — Terrain (10 étapes)

| # | Étape | Statut |
|---|---|---|
| 49 | PWA offline-first (field) | ✅ |
| 50 | Inspections / missions (field_mobile) | ✅ |
| 51 | GPS opt-in (`field_gps_tracking_enabled`) | ✅ |
| 52 | Synchronisation + conflits (offline) | ✅ |
| 53 | Contrôle terrain (field_control) | ✅ |
| 54 | Tests intégration field | ✅ |
| 55 | Tests unitaires field_mobile models | ✅ |
| 56 | Empreintes GPS autorisées seulement | ✅ |
| 57 | File d'attente offline + retry | ✅ |
| 58 | Conflits résolution (payload_hash) | ✅ |

## Phase 5 — Data & Médias (10 étapes)

| # | Étape | Statut |
|---|---|---|
| 59 | Data warehouse (dw) + ETL | ✅ |
| 60 | Tableau de bord BI (analytics) | ✅ |
| 61 | Empreintes audio (acoustic) opt-in | ✅ |
| 62 | Revue humaine (media) | ✅ |
| 63 | Intelligence média (media_intelligence) | ✅ |
| 64 | Détection anomalies (duplicate/anomaly/missing/mismatch) | ✅ |
| 65 | Prévisions (forecast) + confidence | ✅ |
| 66 | Tests intégration dw + media | ✅ |
| 67 | Tests unitaires media_intelligence models | ✅ |
| 68 | Qualité données (data quality rules) | 🟡 |

## Phase 6 — Intégrations (7 étapes)

| # | Étape | Statut |
|---|---|---|
| 69 | WIPO Connect (opt-in, stub) | 🟡 |
| 70 | Banques (connecteurs sandbox) | 🟡 |
| 71 | Mobile Money (Orange/MTN/Moov) | 🟡 |
| 72 | Webhooks (unsigned, pending HMAC) | 🟡 |
| 73 | Interop partenaires (`interop_partner_access_enabled`) | 🟡 |
| 74 | Exchange catalogue (catalog_exchange) | ✅ |
| 75 | Tests intégration payments | ✅ |

## Phase 7 — Industrialisation (24 étapes)

| # | Étape | Statut |
|---|---|---|
| 76 | Tests unitaires (40+ fichiers) | ✅ |
| 77 | Tests intégration (16+ scénarios) | ✅ |
| 78 | Bandit SAST gate (HIGH) | ✅ |
| 79 | pip-audit SCA gate (ZÉRO dérogation) | ✅ |
| 80 | CycloneDX SBOM artifact | ✅ |
| 81 | Dependabot auto-update | ✅ |
| 82 | Secret scan (gitleaks pattern) | ✅ |
| 83 | trivy image scan (HIGH/CRITICAL) | ✅ |
| 84 | Compose config validation (REC+PROD) | ✅ |
| 85 | Port binding verification (8501/8502) | ✅ |
| 86 | MFA key validation startup | ✅ |
| 87 | Backup + restore (PRA doc) | ✅ |
| 88 | Security posture endpoint (`/security/posture`) | ✅ |
| 89 | OWASP Top 10 mapping (SECURITY.md) | ✅ |
| 90 | Release readiness checklist | ✅ |
| 91 | Feature matrix tracking | ✅ |
| 92 | E2E recette (26 étapes institutionnelles) | ✗ |
| 93 | Load test | ✗ |
| 94 | PRA dry-run (restore sur REC) | ✗ |
| 95 | Image scan sigstore signature | ✗ |
| 96 | External penetration test | ✗ |
| 97 | SIEM integration + alerting | ✗ |
| 98 | Cap sessions concurrentes (live) | ✗ |
| 99 | HMAC webhook signing | ✗ |

## Synthèse

- **✅ Livré + testé:** 78 étapes
- **🟡 Livré (durcissement):** 9 étapes
- **✗ Non livré:** 12 étapes

**Progression: 87/99 (88%).** Les 12 étapes restantes sont concentrées sur la
recette finale (E2E, load test, PRA dry-run, pen-test) + 3 durcissements
avancés (sigstore, SIEM, cap sessions live, HMAC webhooks). Aucune étape cœur
métier n'est en retard.
