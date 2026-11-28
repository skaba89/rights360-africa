# Phase 12 — Cybersécurité et DevSecOps

## Objectif

Porter le score « Cybersécurité / DevSecOps » de **70 à ~88/100** (cible
roadmap) en ajoutant les surfaces de tracking DevSecOps que la stack sécurité
existante (argon2 + TOTP anti-rejeu + rate limiting + RLS + CSP strict +
audit_events) manquait : journal des événements de sécurité, registre des
secrets (métadonnées seulement), feed des vulnérabilités (SAST/SCA), SBOM,
endpoint de posture agrégée, étape CI de secret scan, + SECURITY.md (mapping
OWASP Top 10). **« Ne pas déclarer invulnérable. »**

Non destructeur : 4 nouvelles tables, aucun ALTER aux tables auth/mfa/audit.

## Schéma (migration 0038, down_revision 0037)

4 tables org-scopées (RLS, ON DELETE CASCADE) :
- `security_events` — journal (event_kind, severity info→critical, detail,
  actor, ip_hash sha256). Index (org, severity, created_at).
- `secrets_registry` — métadonnées seules (key_name, kind, rotation_due_at,
  last_rotated_at, owner_role). **Jamais les valeurs des secrets.**
- `vulnerability_findings` — findings SAST/SCA (scanner, severity, cve,
  component, status open/accepted/resolved/false_positive).
- `sbom_components` — SBOM (component, version, license, supplier). Unique(org, component, version).

## Routeur `security.py` (`/api/v1/security`)

- `GET/POST /events` (security:read/write) — journal événements (ip_hash capturé).
- `GET/POST /secrets` (security:admin) — registre secrets (métadonnées).
- `GET/POST /findings` + `POST /findings/{id}/resolve` (security:read/write).
- `GET/POST /sbom` (security:read/write).
- `GET /posture` (security:read) — posture agrégée : `findings.high_critical_open`,
  `secrets_overdue_rotation`, `sbom_components`, `security_events_24h`,
  `verified_controls` (argon2, TOTP, rate limiting, RLS, CSP, audit),
  `pending` (SAST auto, SCA, image scan, pentest, HMAC webhooks, rotation auto),
  **`declared_invulnerable: false`**.

## RBAC

Nouvelles perms : `security:read` (admin + manager + auditor),
`security:write` (admin + manager), `security:admin` (admin only — secrets
registry). L'auditor peut lire la posture + findings mais pas écrire.

## DevSecOps CI

- **Secret scan** (`scripts/secret_scan.py`, job `api`) : scan patterns
  (AWS/GCP/Stripe/GitHub tokens, private keys, hardcoded password/secret/api_key
  assignments) sur `backend/app`. Allowlist pour fixtures de test. Non-zero
  exit si candidat trouvé. **Pas un substitut à un vrai SAST (bandit/semgrep).**
- **Security integration** (`security_integration.py`, job `docker`) : flow
  complet events/secrets/findings/sbom/posture.

## ⚠️ Limites + validation externe

- **Pas un vrai SAST/SCA** : `secret_scan.py` est un guard léger (regex). L'intégration
  bandit/semgrep/safety/pip-audit est post-déploiement.
- **Pas de scan d'images** : pas de trivy/grype sur l'image Docker.
- **Pas de pentest** : aucun test d'intrusion réalisé (listing `pending`).
- **Secrets registry = métadonnées** : aucune valeur secrète n'est stockée. La
  rotation automatique + le vault (HashiCorp Vault / AWS Secrets Manager) sont
  post-déploiement.
- **Pas de HMAC webhooks** : les webhooks (phase 10) ne sont pas signés HMAC
  (listing `pending`).
- **Posture déclarative** : `declared_invulnerable: false` — la posture liste
  explicitement ce qui est vérifié vs. en attente.

## Tests

- `test_security.py` (unitaire, job `api`) : validation event/secret/finding/sbom, 401.
- `security_integration.py` (intégration, job `docker`) : events+ip_hash, secrets
  registry, findings+resolve, sbom, posture (declared_invulnerable=false), isolation tenant.
