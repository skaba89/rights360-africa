# Phase 10 — Interopérabilité internationale

## Objectif

Porter le score « Interop » de **40 à ~70/100** (cible roadmap) en ajoutant
les imports CSV/Excel, exports structurés CSV, mapping ISRC/ISWC/IPI/ISNI,
doublons + rapports de rejet, connecteurs partenaires REST, webhooks sortants,
API partenaires versionnées, et un stub DDEX/WIPO/CISAC — sur l'échange JSON v1
existant (`exchange.py`). **« Jamais d'accès partenaire inventé ni certification
internationale prétendue. »** Aucune connexion partenaire réelle ni livraison
webhook HTTP n'est effectuée tant que le flag `interop_partner_access_enabled`
n'est pas levé + un contrat réel n'existe.

Non destructeur : 4 nouvelles tables, aucun ALTER aux tables existantes.

## Schéma (migration 0036, down_revision 0035)

4 tables org-scopées (RLS, ON DELETE CASCADE) :
- `interop_import_reports` — runs d'import (csv/excel/json) + détails de rejet
  (`total/accepted/rejected_rows`, `report_json`, `status`).
- `interop_partners` — registre clients API partenaires (`api_version` v1/v2,
  `standard` internal/ddex/wipo_connect/cisac, `base_url`, `credentials_ref`).
- `interop_webhooks` — abonnements webhooks sortants (`event`, `target_url`
  https, `secret_hash` sha256).
- `interop_webhook_deliveries` — ledger de livraison (`status`
  pending/success/failed/skipped, `attempt`, `response_code`).

Platform settings seed : `interop_partner_access_enabled` = `false`.

## Routeur `interop.py` (`/api/v1/interop`)

- `POST /imports/csv` (exchange:write) — import CSV (parse, valide, insère les
  artists, dédoublonne par `member_number`, rapport accepted/rejected).
- `GET /imports/reports` (exchange:read) — historique des imports.
- `GET /exports/artists.csv` (exchange:read) — export CSV structuré.
- `GET/POST /partners` (interop:admin) — registre partenaires.
- `GET/POST /webhooks` + `POST /webhooks/{id}/test` (interop:admin) — webhooks
  sortants + test (livraison `skipped`, pas d'HTTP réel).
- `GET /standards` (exchange:read) — info DDEX/WIPO/CISAC (`certification_claimed: false`).

## RBAC

Nouvelle perm `interop:admin` (admin + manager) pour partners/webhooks.
`exchange:read`/`write` (existing) pour imports/exports/standards.

## ⚠️ Limites + validation externe

- **Pas de vrai connecteur partenaire** : `interop_partners` est un registre
  (config) ; aucun appel HTTP sortant n'est effectué (flag
  `interop_partner_access_enabled` default false).
- **Pas de vraie livraison webhook** : `/webhooks/{id}/test` enregistre une
  livraison `skipped` (pas d'HTTP). Le dispatcher réel (worker + retries +
  signature HMAC) est un travail séparé.
- **Pas d'imports Excel natifs** : seul CSV est implémenté (Excel → CSV côté
  client, ou openpyxl post-déploiement).
- **Pas de vrai DDEX/WIPO Connect** : `/standards` est informatif
  (`mapping_partial` / `not_connected`, `certification_claimed: false`). Les
  mappings ERN/MEAD/WIPO sont post-contrat.
- **Mapping ISRC/ISWC/IPI/ISNI** : la validation normalisation existe dans
  `exchange.py` (depuis les phases précédentes) ; l'import CSV se limite aux
  artists (member_number + legal_name) pour le sandbox.

## Tests

- `test_interop.py` (unitaire, job `api`) : validation partner/webhook, 401.
- `interop_integration.py` (intégration, job `docker`) : CSV import+doublons,
  rapports, export CSV, partners, webhook test (skipped), standards (no cert),
  isolation tenant.
