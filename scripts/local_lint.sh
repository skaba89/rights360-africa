#!/usr/bin/env bash
# Local SAST + secret-scan gate for Rights360 Africa backend.
#
# Mirrors the security steps of the CI api job so a developer catches a
# Bandit/Semgrep or secret-scan regression locally before pushing. Runs in
# seconds, no Docker needed.
#
# Usage:
#   scripts/local_lint.sh                 # run all gates
#   scripts/local_lint.sh --no-bandit     # skip Bandit (if not installed)
#
# Gates (in order, fail-fast):
#   1. AST syntax check on every backend/app/*.py (catches syntax errors).
#   2. scripts/secret_scan.py on backend/app (DevSecOps secret scan).
#   3. bandit -r app -ll (SAST, HIGH severity gate).
#
# Exit codes:
#   0  all gates passed
#   1  a gate failed (message on stderr)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND="$ROOT/backend"

cd "$BACKEND"

RUN_BANDIT=1
for arg in "$@"; do
  case "$arg" in
    --no-bandit) RUN_BANDIT=0 ;;
    -h|--help)
      sed -n '2,18p' "$0"
      exit 0 ;;
    *) echo "unknown arg: $arg" >&2; exit 1 ;;
  esac
done

if [ ! -d app ]; then
  echo "✗ backend/app not found in $BACKEND" >&2
  exit 1
fi

echo "▸ gate 1/3: AST syntax check on backend/app/*.py"
SYNTAX_FAIL=0
for f in app/*.py; do
  if ! python -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" "$f" 2>/dev/null; then
    echo "  ✗ syntax error: $f" >&2
    SYNTAX_FAIL=1
  fi
done
if [ "$SYNTAX_FAIL" -ne 0 ]; then
  echo "✗ AST syntax check failed" >&2
  exit 1
fi
echo "  ✓ syntax OK"

echo "▸ gate 2/3: secret scan (scripts/secret_scan.py)"
if [ ! -f "$ROOT/scripts/secret_scan.py" ]; then
  echo "  ✗ scripts/secret_scan.py not found" >&2
  exit 1
fi
if ! python "$ROOT/scripts/secret_scan.py" app; then
  echo "✗ secret scan failed (possible committed credential)" >&2
  exit 1
fi
echo "  ✓ no secrets detected"

if [ "$RUN_BANDIT" -eq 1 ]; then
  echo "▸ gate 3/3: bandit SAST (HIGH severity gate)"
  if ! command -v bandit >/dev/null 2>&1; then
    echo "  ▸ bandit not installed; installing (requirements-dev.txt)…"
    python -m pip install -q -r requirements-dev.txt 2>/dev/null || python -m pip install -q bandit
  fi
  if ! python -m bandit -r app -ll -q; then
    echo "✗ bandit reported HIGH severity findings" >&2
    exit 1
  fi
  echo "  ✓ bandit clean (no HIGH)"
else
  echo "▸ gate 3/3: bandit SKIPPED (--no-bandit)"
fi

echo ""
echo "✓ all lint gates passed"
exit 0
