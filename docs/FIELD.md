# Phase 7 — Contrôle terrain et mobile

## Objectif

Porter le score « Terrain / mobile » de **65 à ~82/100** (cible roadmap) en
ajoutant les capacités entreprise que le flux terrain existant (0023 :
`field_visits` avec agent_id + GPS e6 + finding + license_snapshot + payload_hash
idempotence + PWA offline coffre chiffré) manquait : rôle agent dédié,
missions/tournées, gestion appareils, photos/justificatifs, signature constats,
vérification licences, gestion conflits sync. **« Pas de surveillance GPS
permanente par défaut ; pas d'auth offline complète tant que non
sécurisée/qualifiée. »**

Non destructeur : la table `field_visits` + son CC d'intégrité restent intactes ;
seules colonnes nullables ajoutées (license_status/mission_id/device_id). Les 2
flags comportementaux (auth offline / GPS tracking) sont des platform settings
semés à `false` → le flux PWA/sync existant est inchangé tant qu'un flag n'est
pas levé (qualification Android/iOS pending).

## Schéma (migration 0033, down_revision 0032)

Six nouvelles tables org-scopées (RLS `tenant_scope`, `ON DELETE CASCADE` sur
les FK org + visit) :

| Table | Rôle | Contraintes notables |
|---|---|---|
| `field_missions` | Tournées planifiées (agent, statut, date) | `status IN (planned/active/completed/cancelled)` |
| `field_mission_stops` | Arrêts ordonnés (opérateur, séquence) | unique(org, mission, sequence), `status IN (pending/done/skipped)` |
| `field_devices` | Appareils enrollés (android/ios/web) | unique(org, fingerprint), `platform IN (...)` |
| `field_visit_attachments` | Photos/justificatifs (content-addressed) | unique(org, visit, sha256), `kind IN (photo/justificatif)`, ≤10MB |
| `field_visit_signatures` | Constats signés (1 signature/visite) | unique(org, visit), `length(signature_hash)=64` |
| `field_sync_conflicts` | Ledger conflits sync + résolution | `conflict_kind IN (duplicate/diverged/timestamp)` |

ALTER `field_visits` : `+license_status` (valid/expired/none, nullable),
`+mission_id`, `+device_id` (nullables). `GRANT UPDATE ON field_visits`.

Platform settings seeds : `field_offline_auth_enabled` /
`field_gps_tracking_enabled` = `false`.

## Routeur `field_mobile.py` (`/api/v1/field/mobile`)

- `GET/POST /missions` + `PATCH /missions/{id}` (field:mission) — tournées.
- `GET/POST /missions/{id}/stops` + `PATCH /missions/{id}/stops/{seq}` (field:mission/write) — arrêts.
- `GET/POST /devices` + `DELETE /devices/{id}` (field:device) — enrollment/révocation.
- `POST /visits/{id}/attachments` + `GET` (field:write/read) — photos/justificatifs (reuse `storage.py`).
- `POST /visits/{id}/signature` (field:sign) — signature constat.
- `POST /visits/{id}/conflicts` + `POST /conflicts/{cid}/resolve` + `GET /conflicts` (field:write/resolve) — conflits sync.

## `field_control.py` patché (hooks comportementaux)

- **`Visit` model** : +`mission_id`, +`device_id` (optionnels, lient la visite à
  la mission + l'appareil utilisé).
- **`FIELDS`** : +license_status, mission_id, device_id (exposés au listing).
- **`submit()`** : dérive `license_status` depuis le snapshot de licences
  (`valid` si une licence active couvre la date de visite, `expired` si licences
  expirées, `none` sinon) + INSERT les 3 nouvelles colonnes. L'idempotence
  payload_hash est préservée (mission_id/device_id inclus dans le digest →
  retry cohérent).

## RBAC

Nouveau rôle **`agent`** (field-only : `field:read/write/mission/device/sign`).
Nouvelles perms `field:mission`, `field:device`, `field:sign` (admin + manager +
agent), `field:resolve` (admin + manager seulement — la résolution de conflit
est une décision managériale). `field:read`/`write` (existing) inchangés.

## ⚠️ Limites + validation externe

- **Pas de PostGIS** : la cartographie exploitants utilise le GPS e6 existant
  (lat/long) ; l'extension PostGIS (« si justifié ») est différée (Phase 9 data
  warehouse).
- **Pas de vraie signature graphique** : `signature_hash` est un sha256 du
  constat signé (preuve d'intention) ; la capture d'image signature est côté
  client (PWA).
- **Pas d'OCR attachments** : les photos sont stockées (content-addressed) mais
  non analysées (Phase 8 media intelligence).
- **Pas de sync résiliente temps-réel** : le ledger de conflits est exposé +
  résolvable, mais le moteur de sync bidirectionnel reste côté client (PWA
  `field-sw.js`).
- **Auth offline / GPS tracking** : flags `field_offline_auth_enabled` /
  `field_gps_tracking_enabled` default `false` ; levée post-qualification
  Android/iOS (sécurité + conforme RGPD/lois locales).

## Tests

- `test_field.py` (unitaire, job `api`) : validation Pydantic (mission, stop,
  device, signature, conflict), storage reuse, 401 routes.
- `field_integration.py` (intégration, job `docker`) : device enroll/revoke,
  mission+stops+status, visit license_status=valid, attachment dedup,
  signature, conflict resolve, list surfaces, isolation tenant.
