#!/usr/bin/env bash
# KnowledgeOS Ops Console V1.1 启动脚本。仅绑定 loopback。
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
export KNOWLEDGEOS_OPS_ROOT="${KNOWLEDGEOS_OPS_ROOT:-$ROOT}"
export KNOWLEDGEOS_OPS_ENV_FILE="${KNOWLEDGEOS_OPS_ENV_FILE:-$KNOWLEDGEOS_OPS_ROOT/staging/.env.staging}"
BIND="${OPS_CONSOLE_BIND:-127.0.0.1}"
PORT="${OPS_CONSOLE_PORT:-18721}"
if [[ "$BIND" != "127.0.0.1" && "$BIND" != "localhost" && "$BIND" != "::1" ]]; then
  echo "Refusing non-loopback bind: $BIND" >&2
  exit 2
fi
cd "$HERE"
exec python3 "$HERE/app.py" --bind "$BIND" --port "$PORT"
