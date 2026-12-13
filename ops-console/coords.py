"""Daniel 5-port lock and official Staging coordinates (Wave-V22-C3 / 总览-01V).

Ops Console V1.1 defaults to the isolated Pharma UAT pilot. Official Staging
ports remain documented and may be probed read-only; they are never written
or remounted by this console.
"""
from __future__ import annotations

# Isolated pilot (default target for the standing console on 18721).
PILOT_POSTGRES_PORT = 55434
PILOT_POSTGRES_DB = "knowledgeos_pharma_uat"
PILOT_POSTGRES_CONTAINER = "knowledgeos-pharma-pilot-postgres"
PILOT_QDRANT_PORT = 16334
PILOT_QDRANT_CONTAINER = "knowledgeos-pharma-pilot-qdrant"
PILOT_SDK_PORT = 18230
PILOT_SDK_BASE = "http://127.0.0.1:18230"
PILOT_OPENBOT_PORT = 18240
PILOT_OPENBOT_BASE = "http://127.0.0.1:18240"
OPS_CONSOLE_PORT = 18721
OPS_CONSOLE_URL = "http://127.0.0.1:18721/"

# Official isolated Staging — do not start, stop, remount, or write.
OFFICIAL_POSTGRES_PORT = 55432
OFFICIAL_POSTGRES_DB = "knowledgeos_v21_staging"
OFFICIAL_POSTGRES_CONTAINER = "knowledgeos-v21-staging-postgres"
OFFICIAL_QDRANT_PORT = 16333
OFFICIAL_QDRANT_CONTAINER = "knowledgeos-v21-staging-qdrant"
OFFICIAL_SDK_PORT = 18210
OFFICIAL_SDK_BASE = "http://127.0.0.1:18210"

FORBIDDEN_OFFICIAL_PORTS = (55432, 16333, 18210, 18220, 18799, 6333, 5432)
