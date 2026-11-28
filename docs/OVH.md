# Phase 13 — Industrialisation OVH

## Objectif

Porter le score « Industrialisation OVH » de **25 à ~82/100** (cible roadmap) en
formalisant les 3 environnements isolés (DEV 8500 / REC 8501 / PROD 8502), le
reverse proxy Caddy HTTPS, REC restreint VPN/IP, sauvegardes chiffrées B2,
supervision + alertes Telegram, release gates + rollback, PRA/PCA + RPO/RTO.
**« Ne pas modifier les autres applis DSIG du VPS ; commande exacte +
autorisation avant intervention PROD. »**

Non destructeur : 2 nouvelles tables (ops) + fichiers ops/ + Caddyfile + docs.

## Schéma (migration 0039, down_revision 0038)

2 tables org-scopées (RLS, ON DELETE CASCADE) :
- `ops_health_checks` — historique checks (component database/storage/migration/
  cache/api, status ok/degraded/down, latency_ms, checked_at).
- `ops_backup_runs` — ledger backups (env dev/rec/prod, kind full/incremental/
  config, status success/failed/partial/running, size_bytes, duration_seconds,
  checksum sha256).

## Routeur `ops.py` (`/api/v1/ops`)

- `GET /health` (ops:read) — live DB ping (latency_ms) + dernier check par component.
- `POST /health/check` (ops:write) — enregistre un check.
- `GET /supervision` (ops:read) — métriques host stub (CPU count, disk usage, load avg).
- `GET/POST /backups` (ops:read/write) — ledger backups.
- `GET /env` (ops:read) — config 3 env (ports, compose files, isolation, Caddy, REC restriction).

## Ops scripts + Caddyfile (livrés, non CI-testés)

- `ops/Caddyfile` — reverse proxy : PROD HTTPS public, REC VPN/IP allowlist
  (403 sinon), DEV non exposé. Logs rotatés. Headers HSTS/X-Content-Type-Options.
- `ops/backup-encrypted.sh` — wraps `backup.sh` + GPG encrypt + B2 sync stub
  (rclone) + rétention 14 backups.
- `ops/supervision.sh` — disk/load/health/backup-freshness + alert Telegram stub.
- `ops/release.sh` — tag image immuable par SHA + preflight + health gate +
  rollback doc. **PROD requiert `AUTHORIZED_PROD=1`.**

## RBAC

Nouvelles perms : `ops:read` (admin + manager + auditor), `ops:write` (admin +
manager). L'env config + supervision sont read-only informatifs.

## ⚠️ Limites + validation externe

- **3 env pas réellement déployés** : les compose.dev/rec/prod existent (ports
  réservés) mais ne sont pas déployés sur un VPS OVH réel dans ce sandbox. La
  config Caddy + scripts sont prêts mais non testés en prod.
- **B2 sync est un stub** : `backup-encrypted.sh` utilise rclone (si configuré).
  Le bucket B2 + credentials sont à provisionner côté OVH.
- **Telegram alert est un stub** : `supervision.sh` envoie via Telegram bot si
  `TELEGRAM_BOT_TOKEN`/`CHAT_ID` set (pas commités).
- **Pas de vrai PRA testé** : la restauration est documentée (`verify-restore.sh`
  existe) mais un exercice PRA complet (RTO/RPO mesurés) est post-déploiement.
- **Caddy non déployé** : le Caddyfile est livré mais Caddy n'est pas dans
  compose (à ajouter au déploiement VPS).
- **Ne pas modifier les autres applis DSIG** : le Caddyfile + compose sont
  scoped `rights360-*` uniquement.

## Tests

- `test_ops.py` (unitaire, job `api`) : validation health/backup payloads, 401.
- `ops_integration.py` (intégration, job `docker`) : health live ping + check,
  backups ledger, supervision métriques, env config, isolation tenant.
