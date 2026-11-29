#!/bin/bash
# First-boot provisioning for the isolated knowledgeos-v21-staging Postgres volume.
# Creates the vector extension (DBA step) and a NOSUPERUSER/NOBYPASSRLS role.
set -euo pipefail

if [ -z "${STAGING_APP_USER:-}" ] || [ -z "${STAGING_APP_PASSWORD:-}" ]; then
  echo "STAGING_APP_USER and STAGING_APP_PASSWORD must be set" >&2
  exit 1
fi

case "${STAGING_APP_USER}" in
  *[^a-zA-Z0-9_]*) echo "STAGING_APP_USER has invalid characters" >&2; exit 1 ;;
esac
case "${POSTGRES_DB}" in
  *[^a-zA-Z0-9_]*) echo "POSTGRES_DB has invalid characters" >&2; exit 1 ;;
esac
case "${STAGING_APP_PASSWORD}" in
  *[^a-zA-Z0-9]*)
    echo "STAGING_APP_PASSWORD must be alphanumeric (use hex) so it can be interpolated safely" >&2
    exit 1
    ;;
esac

psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER}" --dbname "${POSTGRES_DB}" <<EOSQL
CREATE EXTENSION IF NOT EXISTS vector;
CREATE ROLE ${STAGING_APP_USER} LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD '${STAGING_APP_PASSWORD}';
GRANT CONNECT, TEMPORARY ON DATABASE ${POSTGRES_DB} TO ${STAGING_APP_USER};
ALTER DATABASE ${POSTGRES_DB} OWNER TO ${STAGING_APP_USER};
GRANT USAGE, CREATE ON SCHEMA public TO ${STAGING_APP_USER};
ALTER SCHEMA public OWNER TO ${STAGING_APP_USER};
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO ${STAGING_APP_USER};
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO ${STAGING_APP_USER};
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON FUNCTIONS TO ${STAGING_APP_USER};
EOSQL
