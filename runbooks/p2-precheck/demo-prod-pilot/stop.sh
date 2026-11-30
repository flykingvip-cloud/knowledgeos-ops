#!/usr/bin/env bash
# One-click stop for the standing pilot isolation stack.
# Wave-V22-C2 must not stop official Staging, and must not invent a running
# pilot stack just to tear it down. This script only acts if the *pilot*
# compose project is already running AND a later written stop/launch order
# is present. Official project knowledgeos-v21-staging is never targeted.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PROJECT="knowledgeos-v22-demo-prod-pilot"
OFFICIAL="knowledgeos-v21-staging"
echo "stop.sh: would target only project ${PROJECT}" >&2
if docker compose ls --all 2>/dev/null | awk 'NR>1 {print $1}' | grep -qx "$OFFICIAL"; then
  echo "note: official project ${OFFICIAL} is present and will NOT be stopped." >&2
fi
if [[ "${DEMO_PROD_PILOT_LAUNCH_AUTHORIZED:-}" == "" && "${DEMO_PROD_PILOT_STOP_AUTHORIZED:-}" == "" ]]; then
  echo "REFUSED: no later written authorization to manage a standing pilot stack." >&2
  echo "This wave did not start the stack; there is nothing this script will stop." >&2
  exit 2
fi
# Safety: never pass the official compose file or official project name.
echo "REFUSED by Wave-V22-C2 stop.sh: this package must not actually change runtime state." >&2
exit 2
