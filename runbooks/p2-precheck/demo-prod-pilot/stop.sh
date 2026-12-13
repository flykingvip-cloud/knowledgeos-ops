#!/usr/bin/env bash
# One-click stop for the isolated Pharma UAT pilot only.
# Official project knowledgeos-v21-staging is never targeted.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PROJECT="knowledgeos-pharma-pilot"
OFFICIAL="knowledgeos-v21-staging"
COMPOSE="$HERE/docker-compose.demo-prod-pilot.yml"
ENV_FILE="${DEMO_PROD_PILOT_ENV_FILE:-$HERE/.env.demo-prod-pilot}"
echo "stop.sh: would target only project ${PROJECT}" >&2
if docker compose ls --all 2>/dev/null | awk 'NR>1 {print $1}' | grep -qx "$OFFICIAL"; then
  echo "note: official project ${OFFICIAL} is present and will NOT be stopped." >&2
fi
if [[ "${DEMO_PROD_PILOT_STOP_AUTHORIZED:-}" != "AUTH-V22-PHARMA-PILOT-STOP" ]]; then
  echo "REFUSED: DEMO_PROD_PILOT_STOP_AUTHORIZED is missing or is not the pilot-only stop token." >&2
  echo "This script will not stop official Staging, and will not stop the standing pilot without that token." >&2
  exit 2
fi
if [[ ! -f "$ENV_FILE" ]]; then
  echo "REFUSED: missing gitignored env file; refusing to guess a project to stop." >&2
  exit 2
fi
echo "stopping isolated compose project ${PROJECT} only" >&2
docker compose --project-name "$PROJECT" --env-file "$ENV_FILE" -f "$COMPOSE" down
