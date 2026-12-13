#!/usr/bin/env bash
# Health patrol for the isolated Pharma UAT pilot (read-only).
# Starts nothing, stops nothing, and does not touch official Staging containers.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
echo "patrol.sh (read-only) $(date '+%Y-%m-%d %H:%M:%S %Z')"
echo "pilot compose ports: 55434, 16334 (loopback)"
echo "pilot non-compose coordinates: 18230, 18240, 18721 (loopback)"
echo "official ports that must remain untouched: 55432, 16333, 18210, 18220, 18799, 6333"

probe() {
  local name="$1" url="$2"
  local code
  code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 2 "$url" || true)"
  echo "probe ${name}: HTTP ${code:-000} ${url}"
}

echo "--- official Staging (read-only, must stay healthy and unpolluted) ---"
if docker inspect knowledgeos-v21-staging-postgres --format 'postgres {{.State.Health.Status}} started={{.State.StartedAt}} id={{printf "%.12s" .Id}}' 2>/dev/null; then
  :
else
  echo "postgres inspect failed (not started or not visible)"
fi
if docker inspect knowledgeos-v21-staging-qdrant --format 'qdrant {{.State.Health.Status}} started={{.State.StartedAt}} id={{printf "%.12s" .Id}}' 2>/dev/null; then
  :
else
  echo "qdrant inspect failed (not started or not visible)"
fi
probe "official-qdrant-16333" "http://127.0.0.1:16333/readyz"

echo "--- isolated pilot ---"
if docker inspect knowledgeos-pharma-pilot-postgres --format 'pilot-postgres {{.State.Health.Status}} started={{.State.StartedAt}} id={{printf "%.12s" .Id}}' 2>/dev/null; then
  :
else
  echo "pilot postgres inspect failed (not started or not visible)"
fi
if docker inspect knowledgeos-pharma-pilot-qdrant --format 'pilot-qdrant {{.State.Health.Status}} started={{.State.StartedAt}} id={{printf "%.12s" .Id}}' 2>/dev/null; then
  :
else
  echo "pilot qdrant inspect failed (not started or not visible)"
fi
probe "pilot-qdrant-16334" "http://127.0.0.1:16334/readyz"
probe "pilot-sdk-18230-health" "http://127.0.0.1:18230/v1/health"
probe "pilot-openbot-18240" "http://127.0.0.1:18240/health"
probe "ops-console-18721" "http://127.0.0.1:18721/api/health"

echo "--- compose project names (read-only) ---"
docker compose ls --all 2>/dev/null || echo "docker compose ls unavailable"
echo "patrol complete (no start/stop performed)"
