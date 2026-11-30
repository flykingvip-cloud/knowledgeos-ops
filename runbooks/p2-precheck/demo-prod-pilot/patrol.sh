#!/usr/bin/env bash
# Health patrol for the standing pilot isolation stack (read-only).
# Always safe to run: inspects planned ports / official ports, starts nothing,
# stops nothing, and does not touch official Staging containers.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
echo "patrol.sh (read-only) $(date '+%Y-%m-%d %H:%M:%S %Z')"
echo "planned pilot ports: 25432, 26333, 28210, 28721 (loopback)"
echo "official ports that must remain untouched: 55432, 16333, 18210, 18220, 18799, 6333, 18721"

probe() {
  local name="$1" url="$2"
  local code
  code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 2 "$url" || true)"
  echo "probe ${name}: HTTP ${code:-000} ${url}"
}

echo "--- official Staging (read-only, must stay healthy) ---"
if docker inspect knowledgeos-v21-staging-postgres --format 'postgres {{.State.Health.Status}} started={{.State.StartedAt}}' 2>/dev/null; then
  :
else
  echo "postgres inspect failed (not started or not visible)"
fi
if docker inspect knowledgeos-v21-staging-qdrant --format 'qdrant {{.State.Health.Status}} started={{.State.StartedAt}}' 2>/dev/null; then
  :
else
  echo "qdrant inspect failed (not started or not visible)"
fi
probe "official-qdrant-16333" "http://127.0.0.1:16333/readyz"

echo "--- planned pilot ports (expect down unless a later order launched them) ---"
probe "pilot-qdrant-26333" "http://127.0.0.1:26333/readyz"
probe "pilot-sdk-28210-health" "http://127.0.0.1:28210/v1/health"
probe "pilot-console-28721" "http://127.0.0.1:28721/api/health"

echo "--- compose project names (read-only) ---"
docker compose ls --all 2>/dev/null || echo "docker compose ls unavailable"
echo "patrol complete (no start/stop performed)"
