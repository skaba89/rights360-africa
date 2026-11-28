#!/usr/bin/env bash
# PHASE 13 — Encrypted backup + B2 sync stub (wraps ops/backup.sh).
# Usage: bash ops/backup-encrypted.sh rec|prod /absolute/env-file /absolute/backup-dir /absolute/gpg-recipient
# Produces a pg_dump + GPG-encrypted archive + syncs to B2 (rclone stub).
# **Production intervention requires explicit authorization — DSIG policy.**
set -euo pipefail
umask 077
env_name="${1:?Usage: bash ops/backup-encrypted.sh rec|prod ENV_FILE BACKUP_DIR GPG_RECIPI}"
env_file="${2:?Environment file required}"
backup_dir="${3:?Backup directory required}"
gpg_recipient="${4:?GPG recipient (key id or email) required}"

# 1. Plain dump via the existing (hardened) backup script.
dump_path="$(mktemp -u "$backup_dir/rights360-$env_name.XXXXXXXX.dump")"
bash ops/backup.sh "$env_name" "$env_file" "$backup_dir" 1>/dev/null
# backup.sh renames to rights360-$env_name-<timestamp>-<rand>.dump — find latest.
plain="$(ls -t "$backup_dir"/rights360-"$env_name"-*.dump 2>/dev/null | head -1)"
[[ -s "$plain" ]] || { echo "Plain dump missing or empty" >&2; exit 2; }

# 2. GPG-encrypt (symmetric recipient key).
enc="${plain%.dump}.dump.gpg"
gpg --batch --yes --trust-model always --recipient "$gpg_recipient" --encrypt "$plain"
test -s "$enc"
shred -u -- "$plain" 2>/dev/null || rm -f -- "$plain"
sha256sum "$enc" | tee "$enc.sha256"

# 3. B2 sync stub (rclone configured as b2:rights360-backups/$env_name).
if command -v rclone >/dev/null 2>&1 && rclone listremotes 2>/dev/null | grep -q '^b2:'; then
  rclone copyto "$enc" "b2:rights360-backups/$env_name/$(basename "$enc")" --quiet
  rclone copyto "$enc.sha256" "b2:rights360-backups/$env_name/$(basename "$enc.sha256")" --quiet
  echo "B2 sync: OK ($enc)"
else
  echo "B2 sync: SKIPPED (rclone not configured — local-only backup). Configure rclone remote 'b2:' for offsite."
fi

# 4. Retention: keep last 14 encrypted backups locally.
ls -t "$backup_dir"/rights360-"$env_name"-*.dump.gpg 2>/dev/null | tail -n +15 | while read -r old; do
  rm -f -- "$old" "${old%.gpg}.sha256"
done
echo "backup-encrypted: PASS ($env_name) -> $enc"
