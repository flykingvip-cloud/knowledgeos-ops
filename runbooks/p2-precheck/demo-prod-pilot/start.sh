#!/usr/bin/env bash
# One-click start for the standing pilot isolation stack.
# Wave-V22-C2 / 总览-01U does NOT authorize an actual launch.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
AUTH="${DEMO_PROD_PILOT_LAUNCH_AUTHORIZED:-}"
echo "start.sh: standing pilot project=knowledgeos-v22-demo-prod-pilot" >&2
echo "planned ports: 127.0.0.1:25432 (Postgres), 127.0.0.1:26333 (Qdrant HTTP)" >&2
echo "planned non-compose ports: 28210 (SDK), 28721 (Ops Console)" >&2
if [[ -z "$AUTH" ]]; then
  echo "REFUSED: DEMO_PROD_PILOT_LAUNCH_AUTHORIZED is empty." >&2
  echo "Wave-V22-C2 only lands scripts and an offline dry-run (./dryrun.sh)." >&2
  echo "Wait for a later tri-party close and Daniel's written host decision." >&2
  exit 2
fi
# Even if a later order sets the env var, this wave's copy still refuses
# known-unauthorized placeholder values.
if [[ "$AUTH" == "AUTH-V22-PHARMA-UAT-STAGE2-E2E-CLOSURE" || "$AUTH" == "总览-01U" || "$AUTH" == "Wave-V22-C2" ]]; then
  echo "REFUSED: $AUTH does not authorize launching the standing environment." >&2
  exit 2
fi
echo "REFUSED by Wave-V22-C2 start.sh: this package must not actually bring the stack up." >&2
echo "A future written order must replace this guard after the target host is named." >&2
exit 2
