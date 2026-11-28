#!/usr/bin/env bash
# PHASE 13 — Supervision + Telegram alert stub.
# Checks: disk usage, CPU load, app health endpoint, backup freshness.
# Alerts via Telegram bot if any threshold breached. Cron: */5 * * * *.
# **Stub: TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID must be set in env (not committed).**
set -euo pipefail
DISK_THRESH_PCT="${DISK_THRESH_PCT:-85}"
LOAD_THRESH="${LOAD_THRESH:-4.0}"
APP_BASE="${APP_BASE:-http://127.0.0.1:8502}"
BACKUP_MAX_AGE_HOURS="${BACKUP_MAX_AGE_HOURS:-30}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/rights360}"
alerts=()

# 1. Disk usage.
disk_pct=$(df -P / | awk 'NR==2{print $5}' | tr -d '%')
if (( disk_pct >= DISK_THRESH_PCT )); then
  alerts+=("disk ${disk_pct}% >= ${DISK_THRESH_PCT}%")
fi

# 2. CPU load average (1min).
if [[ -r /proc/loadavg ]]; then
  load1=$(awk '{print $1}' /proc/loadavg)
  awk -v l="$load1" -v t="$LOAD_THRESH" 'BEGIN{exit !(l+0 >= t+0)}' && alerts+=("load ${load1} >= ${LOAD_THRESH}")
fi

# 3. App health (GET /api/v1/ops/health requires auth — probe /healthz instead).
if curl -fsS --max-time 5 "$APP_BASE/healthz" >/dev/null 2>&1; then :; else
  alerts+=("app $APP_BASE/healthz unreachable")
fi

# 4. Backup freshness (latest encrypted backup age).
latest=$(ls -t "$BACKUP_DIR"/rights360-*.dump.gpg 2>/dev/null | head -1)
if [[ -n "$latest" ]]; then
  age_h=$(( ( $(date +%s) - $(stat -c %Y "$latest") ) / 3600 ))
  (( age_h > BACKUP_MAX_AGE_HOURS )) && alerts+=("backup stale: ${age_h}h > ${BACKUP_MAX_AGE_HOURS}h")
else
  alerts+=("no encrypted backup found in $BACKUP_DIR")
fi

# 5. Telegram alert (stub — only if token configured).
if (( ${#alerts[@]} > 0 )); then
  msg="Rights360 supervision ALERT: ${alerts[*]}"
  echo "$msg" >&2
  if [[ -n "${TELEGRAM_BOT_TOKEN:-}" && -n "${TELEGRAM_CHAT_ID:-}" ]]; then
    curl -fsS -X POST "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
      -d chat_id="$TELEGRAM_CHAT_ID" -d text="$msg" >/dev/null 2>&1 || echo "Telegram send failed" >&2
  else
    echo "(TELEGRAM_BOT_TOKEN/CHAT_ID not set — alert logged only)" >&2
  fi
  exit 1
fi
echo "supervision: OK (disk ${disk_pct}%, load ${load1:-n/a})"
