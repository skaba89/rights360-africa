# PRA / PCA — Plan de Reprise d'Activité (Rights360 Africa)

## Objectifs

- **RPO** (Recovery Point Objective) : **≤ 24h** (backup chiffré quotidien +
  sync B2). Cible post-déploiement : ≤ 1h (backup incrémental horaire).
- **RTO** (Recovery Time Objective) : **≤ 4h** (restauration pg_restore + B2
  pull + migrate). Cible post-déploiement : ≤ 1h (hot standby).

## 3 environnements isolés

| Env | Port | Exposition | Rôle | Backup |
|---|---|---|---|---|
| DEV | 8500 | localhost / SSH tunnel | Dev + CI | Non (éphémère) |
| REC | 8501 | VPN/IP allowlist (Caddy 403 sinon) | Qualification + pré-prod | Quotidien |
| PROD | 8502 | HTTPS public (Caddy) | Production | Quotidien chiffré + B2 |

Volumes + bases + secrets distincts par env (`COMPOSE_PROJECT_NAME=rights360-<env>`).

## Procédure de sauvegarde (PROD)

```bash
# 1. Backup chiffré (quotidien, cron 02:00 UTC).
bash ops/backup-encrypted.sh prod /absolute/.env.prod /var/backups/rights360 ops@rights360.africa
# 2. Vérification restauration (sur REC, hebdomadaire).
bash ops/verify-restore.sh prod /absolute/.env.rec /var/backups/rights360
```

Le backup produit `rights360-prod-<timestamp>-<rand>.dump.gpg` + `.sha256` +
sync B2 (rclone `b2:rights360-backups/prod/`). Rétention locale 14 jours.

## Procédure de restauration (PRA)

```bash
# 1. Identifier le dernier backup sain (sha256 check).
cd /var/backups/rights360
sha256sum -c rights360-prod-<latest>.dump.gpg.sha256
# 2. Déchiffrer (GPG).
gpg --decrypt rights360-prod-<latest>.dump.gpg > /tmp/restore.dump
# 3. Si backup local indispo, pull depuis B2.
rclone copyto "b2:rights360-backups/prod/rights360-prod-<latest>.dump.gpg" /tmp/restore.dump.gpg
# 4. Stopper l'app PROD.
docker compose -p rights360-prod stop app
# 5. Restaurer la base.
docker compose -p rights360-prod exec -T db pg_restore -U rights360 -d rights360 -Fc --clean < /tmp/restore.dump
# 6. Migrate + redémarrer.
docker compose -p rights360-prod run --rm migrate
docker compose -p rights360-prod up -d --wait app
curl -fsS http://127.0.0.1:8502/healthz
```

## PCA (Plan de Continuité d'Activité)

- **Dégradation DB** : si PROD DB down, bascule sur REC DB (read-only, données
  ≤ 24h). RTO ≤ 4h (restauration backup).
- **Dégradation VPS** : si VPS OVH down, redémarrer sur un VPS de secours +
  pull backup B2 + restore. RTO ≤ 8h (provisionnement VPS + restore).
- **Dégradation app** : rollback image au précédent SHA sain
  (`bash ops/release.sh <prev-sha> prod` avec `AUTHORIZED_PROD=1`). RTO ≤ 30min.

## Supervision + alertes

- `ops/supervision.sh` (cron */5) : disk ≥ 85%, load ≥ 4.0, app unreachable,
  backup stale > 30h → alert Telegram.
- `GET /api/v1/ops/health` : live DB ping + dernier check par component.
- `GET /api/v1/ops/supervision` : métriques host (disk, CPU, load).

## Release gates + rollback

- `ops/release.sh <sha> prod` : tag image immuable par SHA + preflight + health
  gate. **PROD requiert `AUTHORIZED_PROD=1` + commande exacte confirmée.**
- Rollback : `git checkout <prev-sha> && bash ops/release.sh <prev-sha> prod` +
  `docker compose -p rights360-prod up -d --wait app` (revert image).

## ⚠️ Limites

- **RPO/RTO non mesurés enconditions réelles** : objectifs déclarés, à valider
  lors d'un exercice PRA complet post-déploiement.
- **Pas de hot standby** : pas de réplication streaming (post-déploiement).
- **Pas de backup incrémental horaire** : quotidien seulement (cible ≤ 1h RPO
  post-déploiement).
- **B2 + Telegram + Caddy non déployés** : stubs/scripts livrés, à provisionner
  sur le VPS OVH.
