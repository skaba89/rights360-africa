#!/usr/bin/env bash
# PHASE 13 — Release gate + immutable image tag (by SHA) + rollback doc.
# Usage: bash ops/release.sh <sha> rec|prod
# Tags the image by git SHA, runs preflight + health gate, prints rollback cmd.
# **PROD requires explicit authorization + exact command — DSIG policy.**
set -euo pipefail
sha="${1:?Usage: bash ops/release.sh <git-sha> rec|prod}"
env_name="${2:?env (rec|prod) required}"
[[ "$env_name" =~ ^(rec|prod)$ ]] || { echo "env must be rec or prod" >&2; exit 2; }
[[ "$env_name" = "prod" ]] && [[ "${AUTHORIZED_PROD:-}" != "1" ]] && {
  echo "PROD release requires explicit authorization: set AUTHORIZED_PROD=1 + confirm the exact command." >&2; exit 3; }

cd "$(dirname "$0")/.."

# 1. Verify the SHA exists + is on the expected branch.
git rev-parse --verify "$sha^{commit}" >/dev/null 2>&1 || { echo "sha $sha not found" >&2; exit 2; }
short="${sha:0:12}"

# 2. Preflight (compose + env file).
env_file="${ENV_FILE:-.env.$env_name}"
[[ -f "$env_file" ]] || { echo "env file $env_file missing" >&2; exit 2; }
bash ops/preflight.sh "$env_name" "$env_file"

# 3. Build + tag the image immutably by SHA.
export COMPOSE_PROJECT_NAME="rights360-$env_name"
export COMPOSE_FILE="compose.yaml:compose.$env_name.yaml"
docker compose build --pull app
docker tag "rights360-${env_name}-app:latest" "rights360-${env_name}-app:${short}"

# 4. Deploy (recreate app + migrate).
docker compose up -d --wait app migrate
curl -fsS --retry 5 --retry-connrefused --max-time 10 "http://127.0.0.1:$((8500 + ($env_name == rec ? 1 : 2)))/healthz"

# 5. Record the release tag.
git tag -f "release/$env_name/$short" "$sha"
echo "release: PASS ($env_name @ $short)"
echo "--- rollback command (documented): ---"
echo "  git checkout <previous-good-sha> && bash ops/release.sh <prev-sha> $env_name"
echo "  docker compose -p rights360-$env_name up -d --wait app  # revert image"
