# knowledgeos-ops

Private operations repository for KnowledgeOS × OpenBot **Team C (DBA / SRE)**.

This repository holds runbooks, isolated Staging compose files, synthetic fixture
scripts, and sanitized release evidence. It is not a product code repository.

## Role boundary

- Team A owns `flykingvip-cloud/knowledge-sdk` (read-only for Team C).
- Team B owns `flykingvip-cloud/openbot-vp` (read-only for Team C).
- Team C may write only to `flykingvip-cloud/knowledgeos-ops`.

`product_repos_write_authorized=false` is permanent. Do not push, open pull
requests, merge, or edit SQL/source in the two product repositories. If a
product defect is found during a drill, freeze the scene and report it to
governance so Team A or Team B can repair it under a controlled wave.

## P1 immutable freeze pins

Pins are in `pinned-releases/v2.1-freeze.json`. Consume product artifacts at
detached SHAs only; never float with `main`.

- knowledge-sdk: `2028de561b461f8164714121e060067b374207a8`
  - `src/knowledge_sdk/storage/postgres_schema.sql` SHA-256
    `30a218734fe49bc4b7625b215603f8d85a63da4742bdddfecfe0fa869d338a6e`
- openbot-vp: `c3ad32fba805b38e875c4d0357e9badf0312194c`

`openbot-vp` origin/main tip `2c2ea16ecc282741a1ba3632b8ea7e595afe925e` is an
observation only. It is **not** the P1 pin.

Schema note (from the pinned knowledge-sdk tree, not from floating main):

- `knowledge-sdk-migrate --apply` / `migrations.apply()` loads
  `postgres_schema.sql` and records `schema_migrations` version **5**.
- Schema v6 is `knowledge_sdk.storage.migration_v6.upgrade_v6(..., owned_nonproduction=True)`.
- Schema v7 forward/rollback are
  `migration_v7.upgrade_v7` / `migration_v7.rollback_v7`
  with the same `owned_nonproduction=True` guard.
- Do not invent Schema v8/v9 DDL.

## Permanent red lines

1. `product_repos_write_authorized=false`
2. `schema_v7_prod_migration_authorized=false` — no production PostgreSQL, Qdrant, or traffic
3. `schema_v8_v9_ddl_authorized=false`
4. `prod_data_export_by_agents=FORBIDDEN` — Staging uses synthetic fixtures only
5. `EXPERIMENTAL_V3_ENABLED=false`; do not mount `/v3/*`
6. No database migration or traffic cutover without a stage-specific written order
7. Do not touch pre-existing host containers or reuse their volumes
   (including unqualified Postgres/Qdrant already running on the machine)

## Isolated Staging stack

Compose file: `staging/docker-compose.staging.yml`.

Constraints:

- Project name: `knowledgeos-v21-staging`
- Dedicated bridge: `knowledgeos_v21_staging_net`
- Dedicated named volumes (no bind-mount of business data directories)
- Host binds: `127.0.0.1:55432` (Postgres) and `127.0.0.1:16333` (Qdrant HTTP)
- Database name: `knowledgeos_v21_staging`
- Never publish `5432`/`6333` or bind `0.0.0.0`

### Start

```bash
cp staging/env.staging.example staging/.env.staging
# Put strong random passwords only in staging/.env.staging (gitignored).
docker compose --project-name knowledgeos-v21-staging \
  --env-file staging/.env.staging \
  -f staging/docker-compose.staging.yml up -d
```

Do not commit `staging/.env.staging`, dumps, keys, or vendor tarballs.

### Schema v7 drill

See `runbooks/P1-STAGING-SCHEMA-V7-MIGRATION-DRILL.md`. The runner is
`staging/scripts/p1_migration_drill.py`. It must be pointed at this Staging
instance only.

## Evidence

Sanitized reports may be committed (no passwords, tokens, or full DSNs). Raw
dumps stay in gitignored `staging/.local/`.
