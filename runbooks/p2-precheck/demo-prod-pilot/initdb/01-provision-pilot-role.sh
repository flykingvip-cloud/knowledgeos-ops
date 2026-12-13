#!/bin/bash
# First-boot provisioning for the isolated knowledgeos-pharma-pilot Postgres volume.
# Creates the vector extension and a NOSUPERUSER/NOBYPASSRLS pilot app role.
# Hard-refuses official Staging database names.
set -euo pipefail

if [ -z "${PILOT_APP_USER:-}" ] || [ -z "${PILOT_APP_PASSWORD:-}" ]; then
  echo "PILOT_APP_USER and PILOT_APP_PASSWORD must be set" >&2
  exit 1
fi
if [ -z "${POSTGRES_DB:-}" ]; then
  echo "POSTGRES_DB must be set" >&2
  exit 1
fi

case "${PILOT_APP_USER}" in
  *[^a-zA-Z0-9_]*) echo "PILOT_APP_USER has invalid characters" >&2; exit 1 ;;
esac
case "${POSTGRES_DB}" in
  *[^a-zA-Z0-9_]*) echo "POSTGRES_DB has invalid characters" >&2; exit 1 ;;
esac
case "${PILOT_APP_PASSWORD}" in
  *[^a-zA-Z0-9]*)
    echo "PILOT_APP_PASSWORD must be alphanumeric (use hex) so it can be interpolated safely" >&2
    exit 1
    ;;
esac

if [ "${POSTGRES_DB}" = "knowledgeos_v21_staging" ]; then
  echo "REFUSED: initdb will not provision official Staging database name knowledgeos_v21_staging" >&2
  exit 2
fi
if [ "${POSTGRES_DB}" != "knowledgeos_pharma_uat" ]; then
  echo "REFUSED: POSTGRES_DB must be knowledgeos_pharma_uat (got ${POSTGRES_DB})" >&2
  exit 2
fi

psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER}" --dbname "${POSTGRES_DB}" <<EOSQL
CREATE EXTENSION IF NOT EXISTS vector;
CREATE ROLE ${PILOT_APP_USER} LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD '${PILOT_APP_PASSWORD}';
GRANT CONNECT, TEMPORARY ON DATABASE ${POSTGRES_DB} TO ${PILOT_APP_USER};
ALTER DATABASE ${POSTGRES_DB} OWNER TO ${PILOT_APP_USER};
GRANT USAGE, CREATE ON SCHEMA public TO ${PILOT_APP_USER};
ALTER SCHEMA public OWNER TO ${PILOT_APP_USER};
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO ${PILOT_APP_USER};
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO ${PILOT_APP_USER};
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON FUNCTIONS TO ${PILOT_APP_USER};
EOSQL
