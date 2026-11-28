# Phase 14 — Commercialisation SaaS

## Objectif

Porter le score « Commercialisation SaaS » de **15 à ~70/100** (cible roadmap,
dernière phase) en ajoutant le modèle SaaS modulaire : offres par institution,
abonnements, quotas, facturation abo, environnements démo, onboarding, CGU/SLA,
réversibilité/export données. **« Démo BGDA avec données synthétiques, sans logo
officiel ni affiliation suggérée. »** Builds sur les entitlements +
invitations existants.

Non destructeur : 5 nouvelles tables, aucun ALTER aux tables existantes.

## Schéma (migration 0040, down_revision 0039)

5 tables :
- `saas_plans` — catalogue offres (tier free/starter/pro/enterprise, price_minor,
  currency XOF, billing_cycle monthly/yearly, module_set JSON, max_users/
  max_works/storage_gb). Unique(tier). RLS permissive (catalog visible).
- `saas_subscriptions` — abonnement org (plan_id, status trialing/active/
  past_due/canceled, current_period_end). Unique(org).
- `saas_quota_usage` — usage par ressource (users/works/storage_gb/operators/
  licenses) vs limite. Unique(org, resource, period).
- `saas_demo_instances` — démos éphémères (template `*_synthetic`, expires_at,
  status active/expired/purged). CC `template LIKE '%_synthetic'`.
- `saas_contracts` — acceptation CGU/SLA/privacy/reversibility (version,
  accepted_by, accepted_at).

## Routeur `commerce.py` (`/api/v1/commerce`)

- `GET/POST /plans` (commerce:read/admin) — catalogue offres.
- `GET/POST /subscriptions` (commerce:read/write) — abonnement org (upsert).
- `GET /quotas` (commerce:read) — quotas live-computed (users/works/operators
  vs plan limits).
- `POST /demo` (commerce:write) — instance démo éphémère (synthetic, no affiliation).
- `GET/POST /contracts` (commerce:read/write) — acceptation CGU/SLA.
- `GET /export` (commerce:read) — **réversibilité** : export JSON des données
  org (artists/works/operators) + Content-Disposition attachment.

## RBAC

Nouvelles perms : `commerce:read` (admin + manager + auditor), `commerce:write`
(admin + manager), `commerce:admin` (admin only — plan catalog management).

## ⚠️ Limites + validation externe

- **Pas de facturation abo réelle** : `saas_subscriptions` tracke l'abonnement
  mais ne déclenche pas de paiement (pas de connecteur Orange/MTN/stripe).
  La facturation abo est post-déploiement.
- **Pas de quotas enforced** : `GET /quotas` calcule l'usage mais ne bloque pas
  les créations au-delà des limites (soft limit). L'enforcement est post-déploiement.
- **Démo = stub** : `POST /demo` crée un enregistrement démo (template synthetic)
  mais ne provisionne pas un vrai env démo (données synthétiques à seed séparément).
- **Pas de vrais contrats** : `saas_contracts` tracke l'acceptation mais les
  textes CGU/SLA/privacy/réversibilité sont à rédiger côté juridique.
- **Export partiel** : `GET /export` exporte artists/works/operators (pas les
  licenses/invoices/etc.). L'export complet est post-déploiement.
- **Pas de logo officiel ni affiliation** : la démo BGDA utilise des données
  synthétiques, sans logo ni affiliation suggérée (roadmap).

## Tests

- `test_commerce.py` (unitaire, job `api`) : validation plan/subscription/
  contract, 401.
- `commerce_integration.py` (intégration, job `docker`) : plan catalog,
  subscription (active), quotas (live users/works), demo (synthetic no affiliation),
  contract (cgu), export (réversibilité JSON), isolation tenant.
