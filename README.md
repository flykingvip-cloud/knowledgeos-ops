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

## Immutable freeze pins

Pins are in `pinned-releases/v2.1-freeze.json` (source of truth). Consume
product artifacts at detached SHAs only; never float with `main`. Current
active anchors (P1-R4 / 总览-01S accepted, unchanged by Wave-V22-C1):

- knowledge-sdk: `28cd6473ec241c14a4d0993116164555b60b4ced`
  - `src/knowledge_sdk/storage/postgres_schema.sql` SHA-256
    `30a218734fe49bc4b7625b215603f8d85a63da4742bdddfecfe0fa869d338a6e`
- openbot-vp: `dace9fd9e45dd74360ec2fe5889bcc13e2b2fc0b`

Historical anchors retained in the freeze file: `2028de56` / `e84809a` /
`3c72ce0` / `c3ad32fb`. Do not treat a later floating `origin/main` tip as
the pin.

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

## Wave-V22-C1 deliverables (Pharma UAT Stage 1)

Authorized by `AUTH-V22-PHARMA-UAT-STAGE1-LAUNCH` / 总览-01T. These trees do
not authorize production migration or a new Demo-Prod host.

- `runbooks/p2-precheck/` — standing-environment checklists and the isolated
  Staging cold-backup / offline-restore drill evidence.
- `ops-console/` — originally KnowledgeOS Ops Console V1 (loopback only).
- `pharma-uat/` — originally 100% synthetic Pharma UAT Kit V1.
- `V22_C1_TEAM_C_PHARMA_UAT_STAGE1_DELIVERY_REPORT.md` — Stage 1 receipt.

## Wave-V22-C2 deliverables (Pharma UAT Stage 2)

Authorized by `AUTH-V22-PHARMA-UAT-STAGE2-E2E-CLOSURE` / 总览-01U. Freeze pins
are unchanged. This wave does not authorize production migration and does
not authorize launching a Dedicated Demo-Prod host.

- `ops-console/` — KnowledgeOS Ops Console V1.1 (loopback only). Start with
  `ops-console/start.sh` and open `http://127.0.0.1:18721/`. View 2 calls
  `GET /v2/spaces/{space_id}/kbs`; view 3 filters `GET /v2/audit/events`.
  Self-test covers offline degrade and an online Mock SDK.
- `pharma-uat/` — Pharma UAT Kit V2: four synthetic pipeline documents and
  the 15-minute five-act acceptance script. Seed scripts still refuse
  official Staging.
- `runbooks/p2-precheck/demo-prod-pilot/` — start/stop/patrol scripts and
  an offline dry-run for a port-isolated standing pilot stack. Scripts
  only; the stack is not started in this wave.
- `V22_C2_TEAM_C_PHARMA_UAT_STAGE2_DELIVERY_REPORT.md` — Stage 2 receipt.

## Evidence

Sanitized reports may be committed (no passwords, tokens, or full DSNs). Raw
dumps stay in gitignored `staging/.local/`.
