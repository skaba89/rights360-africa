#!/usr/bin/env bash
# Local end-to-end smoke test for a running Rights360 Africa API.
#
# Hits the public routes (healthz, readyz, /, /portal) + the auth gate
# (/api/v1/analytics/summary -> 401) and checks status + key content. Complements
# scripts/local_lint.sh (SAST) + scripts/local_coverage.sh (unit tests) for a
# full local pre-push loop.
#
# Usage:
#   scripts/local_e2e.sh                 # default URL http://localhost:8000
#   scripts/local_e2e.sh http://rec:8501 # custom URL
#   scripts/local_e2e.sh --skip-readyz   # skip /readyz (no DB configured)
#
# Exit codes:
#   0  all checks passed
#   1  a check failed (message on stderr)
#   2  the API is not reachable
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

BASE_URL="http://localhost:8000"
SKIP_READYZ=0
for arg in "$@"; do
  case "$arg" in
    --skip-readyz) SKIP_READYZ=1 ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    http*) BASE_URL="$arg" ;;
    *) echo "unknown arg: $arg" >&2; exit 1 ;;
  esac
done

echo "▸ E2E smoke against $BASE_URL"

# --- reachability ---
if ! curl -sf -o /dev/null "$BASE_URL/healthz"; then
  echo "✗ API not reachable at $BASE_URL/healthz (is it running?)" >&2
  exit 2
fi

FAIL=0

check() {
  local label="$1" expected="$2" actual="$3"
  if [ "$actual" = "$expected" ]; then
    echo "  ✓ $label ($actual)"
  else
    echo "  ✗ $label: expected $expected, got $actual" >&2
    FAIL=1
  fi
}

# --- /healthz (liveness, public) ---
H=$(curl -s -o /tmp/e2e_health.json -w "%{http_code}" "$BASE_URL/healthz")
check "/healthz status" "200" "$H"
if [ "$H" = "200" ]; then
  python3 -c "import json; b=json.load(open('/tmp/e2e_health.json')); assert b.get('status')=='ok' and b.get('service')=='rights360-api', b" 2>/dev/null \
    && echo "  ✓ /healthz body {status:ok, service:rights360-api}" \
    || { echo "  ✗ /healthz body mismatch" >&2; FAIL=1; }
fi

# --- /readyz (readiness, DB-gated) ---
if [ "$SKIP_READYZ" -eq 0 ]; then
  R=$(curl -s -o /dev/null -w "%{http_code}" "$BASE_URL/readyz")
  if [ "$R" = "200" ]; then
    echo "  ✓ /readyz status 200 (DB reachable)"
  elif [ "$R" = "503" ]; then
    echo "  ▸ /readyz 503 (DB unreachable — expected if no DB configured; use --skip-readyz)"
    FAIL=1
  else
    echo "  ✗ /readyz unexpected status $R" >&2; FAIL=1
  fi
else
  echo "  ▸ /readyz SKIPPED (--skip-readyz)"
fi

# --- / (home page) ---
HOME_STATUS=$(curl -s -o /tmp/e2e_home.html -w "%{http_code}" "$BASE_URL/")
check "/ status" "200" "$HOME_STATUS"
if [ "$HOME_STATUS" = "200" ]; then
  grep -q "Rights360 Africa" /tmp/e2e_home.html && echo "  ✓ / contains 'Rights360 Africa'" || { echo "  ✗ / missing 'Rights360 Africa'" >&2; FAIL=1; }
  grep -qi "<html lang=\"fr\">" /tmp/e2e_home.html && echo "  ✓ / <html lang=\"fr\">" || { echo "  ✗ / missing <html lang=\"fr\">" >&2; FAIL=1; }
fi

# --- /portal (CSP headers) ---
P=$(curl -s -o /dev/null -D /tmp/e2e_portal_headers -w "%{http_code}" "$BASE_URL/portal")
check "/portal status" "200" "$P"
if [ "$P" = "200" ]; then
  grep -qi "content-security-policy:" /tmp/e2e_portal_headers && echo "  ✓ /portal has Content-Security-Policy" || { echo "  ✗ /portal missing CSP" >&2; FAIL=1; }
  grep -qi "x-frame-options: DENY" /tmp/e2e_portal_headers && echo "  ✓ /portal X-Frame-Options DENY" || { echo "  ✗ /portal missing X-Frame-Options" >&2; FAIL=1; }
fi

# --- /api/v1/analytics/summary (auth gate -> 401) ---
A=$(curl -s -o /dev/null -w "%{http_code}" "$BASE_URL/api/v1/analytics/summary")
check "/api/v1/analytics/summary unauth" "401" "$A"

# --- cleanup ---
rm -f /tmp/e2e_health.json /tmp/e2e_home.html /tmp/e2e_portal_headers

echo ""
if [ "$FAIL" -eq 0 ]; then
  echo "✓ all E2E smoke checks passed"
  exit 0
else
  echo "✗ some E2E checks failed" >&2
  exit 1
fi
