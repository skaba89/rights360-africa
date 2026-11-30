#!/usr/bin/env bash
# Local coverage gate for Rights360 Africa backend.
#
# Runs the pure unit tests with coverage + optionally fails if the total
# coverage falls below a threshold. The CI api job only REPORTS coverage
# (no --cov-fail-under); this script gives developers a local gate so a
# coverage regression is caught before pushing.
#
# Usage:
#   scripts/local_coverage.sh                 # report only, exit 0
#   scripts/local_coverage.sh 45              # fail if coverage < 45%
#   COV_THRESHOLD=50 scripts/local_coverage.sh
#
# Exit codes:
#   0  tests passed (+ coverage >= threshold if set)
#   1  tests failed
#   2  tests passed but coverage below threshold
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND="$ROOT/backend"

THRESHOLD="${COV_THRESHOLD:-}"
if [ $# -ge 1 ]; then
  THRESHOLD="$1"
fi

cd "$BACKEND"

if [ ! -f requirements-dev.txt ]; then
  echo "✗ requirements-dev.txt not found in $BACKEND" >&2
  exit 1
fi

# Ensure deps are present (idempotent, quiet)
if ! python -c "import pytest, pytest_cov" 2>/dev/null; then
  echo "▸ installing dev dependencies (requirements-dev.txt)…"
  python -m pip install -q -r requirements-dev.txt
fi

echo "▸ running pure unit tests with coverage…"
echo "  threshold: ${THRESHOLD:-(report only)}"
echo ""

if [ -n "$THRESHOLD" ]; then
  set +e
  python -m pytest tests/ \
    --cov=app \
    --cov-report=term-missing \
    --cov-fail-under="$THRESHOLD" \
    -q
  STATUS=$?
  set -e
else
  set +e
  python -m pytest tests/ \
    --cov=app \
    --cov-report=term-missing \
    -q
  STATUS=$?
  set -e
fi

# pytest-cov exit code 2 = tests passed but coverage below --cov-fail-under
if [ "$STATUS" -eq 2 ]; then
  echo ""
  echo "✗ coverage below threshold ${THRESHOLD}% (tests passed)" >&2
  exit 2
elif [ "$STATUS" -ne 0 ]; then
  echo ""
  echo "✗ tests failed (exit ${STATUS})" >&2
  exit 1
fi

echo ""
if [ -n "$THRESHOLD" ]; then
  echo "✓ tests passed + coverage >= ${THRESHOLD}%"
else
  echo "✓ tests passed (coverage reported above)"
fi
exit 0
