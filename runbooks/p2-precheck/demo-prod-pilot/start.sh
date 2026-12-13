#!/usr/bin/env bash
# One-click start for the isolated Pharma UAT pilot (Postgres 55434 + Qdrant 16334).
# Does not start Pilot SDK 18230, Pilot OpenBot 18240, or Ops Console 18721.
# Never targets official Staging project knowledgeos-v21-staging or ports 55432 / 16333.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PROJECT="knowledgeos-pharma-pilot"
OFFICIAL="knowledgeos-v21-staging"
COMPOSE="$HERE/docker-compose.demo-prod-pilot.yml"
ENV_FILE="${DEMO_PROD_PILOT_ENV_FILE:-$HERE/.env.demo-prod-pilot}"
AUTH="${DEMO_PROD_PILOT_LAUNCH_AUTHORIZED:-}"
ALLOWED_AUTH="AUTH-V22-PHARMA-PILOT-LIVE-LAUNCH-AND-UAT"
C2_REFUSED_AUTH=('AUTH-V22-PHARMA-UAT-STAGE2-E2E-CLOSURE' '总览-01U' 'Wave-V22-C2')

echo "start.sh: isolated pilot project=${PROJECT}" >&2
echo "compose binds: 127.0.0.1:55434 (Postgres knowledgeos_pharma_uat), 127.0.0.1:16334 (Qdrant)" >&2
echo "non-compose coordinates (not started here): 18230 (Pilot SDK), 18240 (Pilot OpenBot), 18721 (Ops V1.1)" >&2

if [[ -z "$AUTH" ]]; then
  echo "REFUSED: DEMO_PROD_PILOT_LAUNCH_AUTHORIZED is empty." >&2
  echo "Set it to ${ALLOWED_AUTH} (Wave-V22-C3 / 总览-01V) to launch the isolated pilot." >&2
  exit 2
fi
for refused in "${C2_REFUSED_AUTH[@]}"; do
  if [[ "$AUTH" == "$refused" ]]; then
    echo "REFUSED: $AUTH does not authorize launching the standing pilot environment." >&2
    exit 2
  fi
done
if [[ "$AUTH" != "$ALLOWED_AUTH" && "$AUTH" != "总览-01V" && "$AUTH" != "Wave-V22-C3" ]]; then
  echo "REFUSED: unrecognized authorization token (value not printed)." >&2
  exit 2
fi

if [[ ! -f "$ENV_FILE" ]]; then
  echo "REFUSED: missing gitignored env file (copy env.demo-prod-pilot.example and fill secrets)." >&2
  exit 2
fi

# Load selected keys only; never print values.
load_key() {
  local key="$1"
  local line
  line="$(grep -E "^${key}=" "$ENV_FILE" | tail -n 1 || true)"
  printf '%s' "${line#*=}"
}

COMPOSE_PROJECT_NAME="$(load_key COMPOSE_PROJECT_NAME)"
POSTGRES_DB="$(load_key POSTGRES_DB)"
POSTGRES_HOST_PORT="$(load_key POSTGRES_HOST_PORT)"
QDRANT_HOST_PORT="$(load_key QDRANT_HOST_PORT)"
COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-$PROJECT}"
POSTGRES_DB="${POSTGRES_DB:-}"
POSTGRES_HOST_PORT="${POSTGRES_HOST_PORT:-55434}"
QDRANT_HOST_PORT="${QDRANT_HOST_PORT:-16334}"

if [[ "$COMPOSE_PROJECT_NAME" != "$PROJECT" ]]; then
  echo "REFUSED: COMPOSE_PROJECT_NAME must be ${PROJECT}" >&2
  exit 2
fi
if [[ "$POSTGRES_DB" != "knowledgeos_pharma_uat" ]]; then
  echo "REFUSED: POSTGRES_DB must be knowledgeos_pharma_uat" >&2
  exit 2
fi
if [[ "$POSTGRES_HOST_PORT" != "55434" || "$QDRANT_HOST_PORT" != "16334" ]]; then
  echo "REFUSED: host ports must be 55434 / 16334 (Daniel 5-port lock)." >&2
  exit 2
fi
if grep -Eq 'knowledgeos-v21-staging|knowledgeos_v21_staging|55432|16333' "$COMPOSE"; then
  echo "REFUSED: compose file must not name official Staging project, database, or ports." >&2
  exit 2
fi

port_holder() {
  local port="$1"
  lsof -nP -iTCP:"$port" -sTCP:LISTEN 2>/dev/null | awk 'NR>1{print $1,$2,$9}' | head -n 1
}

is_our_container() {
  local name="$1"
  docker inspect "$name" --format '{{.State.Running}}' >/dev/null 2>&1
}

for port in 55434 16334; do
  holder="$(port_holder "$port" || true)"
  if [[ -n "$holder" ]]; then
    if [[ "$port" == "55434" ]] && is_our_container "knowledgeos-pharma-pilot-postgres"; then
      echo "note: ${port} already held by isolated pilot container (will be reused)" >&2
      continue
    fi
    if [[ "$port" == "16334" ]] && is_our_container "knowledgeos-pharma-pilot-qdrant"; then
      echo "note: ${port} already held by isolated pilot container (will be reused)" >&2
      continue
    fi
    echo "REFUSED: port ${port} is already in use by a non-pilot listener." >&2
    exit 2
  fi
done

if docker compose ls --all 2>/dev/null | awk 'NR>1 {print $1}' | grep -qx "$OFFICIAL"; then
  echo "note: official project ${OFFICIAL} is present and will NOT be started, stopped, or remounted." >&2
fi

echo "launching isolated compose project ${PROJECT} (postgres+qdrant only)" >&2
docker compose --project-name "$PROJECT" --env-file "$ENV_FILE" -f "$COMPOSE" up -d
echo "waiting for container healthchecks" >&2
for i in $(seq 1 60); do
  pg="$(docker inspect knowledgeos-pharma-pilot-postgres --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' 2>/dev/null || echo missing)"
  qd="$(docker inspect knowledgeos-pharma-pilot-qdrant --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' 2>/dev/null || echo missing)"
  echo "health attempt ${i}: postgres=${pg} qdrant=${qd}" >&2
  if [[ "$pg" == "healthy" && "$qd" == "healthy" ]]; then
    echo "pilot infrastructure is healthy on 127.0.0.1:55434 and 127.0.0.1:16334" >&2
    echo "18230 / 18240 / 18721 were not started by this script" >&2
    exit 0
  fi
  sleep 2
done
echo "ERROR: pilot containers did not become healthy in time" >&2
exit 1
