#!/usr/bin/env bash
# Offline dry-run self-test wrapper. Starts no containers or processes
# of the standing environment.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
exec python3 "$HERE/dryrun.py" "$@"
