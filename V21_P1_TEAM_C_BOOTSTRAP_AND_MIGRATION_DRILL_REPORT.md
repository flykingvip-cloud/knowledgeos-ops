# V21_P1_TEAM_C_BOOTSTRAP_AND_MIGRATION_DRILL_REPORT

Authority: `AUTH-V21-P1-TEAM-C-BOOTSTRAP-AND-MIGRATION-DRILL` (总览-01I).  
Team: Team C (DBA / SRE).  
Timezone for all local host times below: **Asia/Shanghai (CST, UTC+8)**.  
UTC timestamps are converted when restated.

This report contains only measured facts from the P1 Phase 1A + Phase 1B drill
on UPBEYONDdeMacBook Pro. It does not contain passwords, tokens, or full
connection strings. Raw dumps remain in gitignored `staging/.local/`.

Permanent red lines remained in force: `product_repos_write_authorized=false`,
`schema_v7_prod_migration_authorized=false`, `schema_v8_v9_ddl_authorized=false`,
`prod_data_export_by_agents=FORBIDDEN`, `EXPERIMENTAL_V3_ENABLED=false`.
No write was made to `knowledge-sdk` or `openbot-vp`. No production database,
production Qdrant, or production traffic was contacted. No Schema v8/v9 DDL
was introduced. No pre-existing host container was connected, inspected for
data, restarted, stopped, or reused for volumes.

## 1. knowledgeos-ops visibility and local initialization (P1-C0)

Pre-push visibility was re-checked via GitHub API at the start of this
execution window: `flykingvip-cloud/knowledgeos-ops` `id=1476281780`,
`private=true`, `visibility=private`, empty (`size=0`, no prior commit).
The repository had been switched to Private at 2026-11-29 13:37 Asia/Shanghai
under explicit owner authorization (GitHub `updated_at` 2026-11-29 05:37:11Z).

Local path `/Users/daniel/AI VP/knowledgeos-ops` was initialized at
2026-11-29 13:51:31 Asia/Shanghai:

- `git init -b main`
- `origin` = `https://github.com/flykingvip-cloud/knowledgeos-ops.git`
- Strict `.gitignore` was written first, then README, pin file, compose,
  runbook, and synthetic fixture scripts.
- `staging/.env.staging` was generated with hex passwords, mode `600`, and
  confirmed ignored (`git check-ignore` matched `staging/.env.staging`).
- No product repository was cloned and no product remote was added.

Pin file: `pinned-releases/v2.1-freeze.json`.

Immutable P1 pins:

- knowledge-sdk `2028de561b461f8164714121e060067b374207a8`
- `src/knowledge_sdk/storage/postgres_schema.sql` SHA-256
  `30a218734fe49bc4b7625b215603f8d85a63da4742bdddfecfe0fa869d338a6e`
  (10550 bytes, LF)
- openbot-vp `c3ad32fba805b38e875c4d0357e9badf0312194c`

Observed, **not** a P1 pin: openbot-vp `origin/main`
`2c2ea16ecc282741a1ba3632b8ea7e595afe925e` (ahead by 8).

## 2. Isolated Docker Staging stack (P1-C1)

Pre-existing host containers were snapshotted before `compose up`
(87 container records). After start, the only added ID/name pairs were
the two new Staging containers; zero pre-existing ID/name pairs were
missing. The same check after the migration drill was unchanged.

New project (only these were started or managed):

| Item | Measured value |
| --- | --- |
| Compose project | `knowledgeos-v21-staging` |
| Network | `knowledgeos_v21_staging_net` (bridge); members are only the two Staging containers |
| Volumes | `knowledgeos_v21_staging_pgdata`, `knowledgeos_v21_staging_qdrant` (new named volumes; no bind-mount of business data directories) |
| Postgres container | `knowledgeos-v21-staging-postgres` (`75e702c1da89`) |
| Qdrant container | `knowledgeos-v21-staging-qdrant` (`949e37fcdf47`) |
| Postgres image | `pgvector/pgvector:pg17` (`sha256:ea96e1a928194d1e68177f53a4d05cf972ce6bbf2eeff6d7e94b447b95c6395c`), repo digest `pgvector/pgvector@sha256:b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd` |
| Qdrant image | `qdrant/qdrant:v1.20.2` (`sha256:a0763dde5872443c71f032ad37877db1558727d78d30ee76477ec40180cf725e`), repo digest `qdrant/qdrant@sha256:d277592721d2e3b73f9b797b53cf05e6a5bb2134f6d13fdbda4ca51782afbcac` |
| Host binds | Postgres `127.0.0.1:55432` → container `5432`; Qdrant `127.0.0.1:16333` → container `6333` (confirmed by `docker port`, `HostConfig.PortBindings`, and `lsof`). Qdrant gRPC `6334` is not published on the host. |
| Database name | `knowledgeos_v21_staging` (owner `knowledgeos_staging`) |
| Health | Both Docker healthchecks were `healthy` at 13:52:41 Asia/Shanghai, and again at 13:53:55 after the drill. Host `http://127.0.0.1:16333/readyz` returned HTTP 200 and body `all shards are ready`. Qdrant root payload reported version `1.20.2`, commit `23065a0bf6857c3e5da45f6c8939cc746cc0580e`. |
| Extension | `vector` 0.8.7 (provisioned at first boot by the DBA init script) |
| App role | `knowledgeos_staging`: `rolsuper=false`, `rolbypassrls=false`, login enabled; owner of database and `public` schema |

Image selection, from knowledge-sdk `@2028de56` only:

- CI and `deploy/openbot-sandbox/compose.postgres.yaml` default to
  `pgvector/pgvector:pg17` because `docs/postgres.md` treats `CREATE EXTENSION vector`
  as an optional DBA-provisioned capability.
- `docs/acceptance/2026-11-23/README.md` at the same pin records Qdrant `1.20.2`
  / commit `23065a0bf6857c3e5da45f6c8939cc746cc0580e`. The Staging container
  reported the same version and commit.

Inside the Postgres container `listen_addresses=*`, which is the image default;
the host publish remains loopback-only (`127.0.0.1:55432`). Ports `55432` and
`16333` were free before start. Host `5432` was already occupied by unrelated
listeners and was not used.

## 3. knowledge-sdk files used (read-only pin)

A source tarball of `knowledge-sdk@2028de561b461f8164714121e060067b374207a8`
was downloaded into gitignored `staging/.local/vendor/` (not a git clone; no
product remote). Recomputed SHA-256 of
`src/knowledge_sdk/storage/postgres_schema.sql`:

- bytes: `10550`
- SHA-256: `30a218734fe49bc4b7625b215603f8d85a63da4742bdddfecfe0fa869d338a6e`
- result: **match**

Official entry points used from that tree (no invented DDL):

- `src/knowledge_sdk/storage/postgres_schema.sql`
- `src/knowledge_sdk/storage/migrations.py` (`apply`, `status`; this is also
  the `knowledge-sdk-migrate` CLI)
- `src/knowledge_sdk/storage/migration_v6.py` (`upgrade_v6`)
- `src/knowledge_sdk/storage/migration_v7.py` (`upgrade_v7`, `rollback_v7`)
- `src/knowledge_sdk/storage/postgres_store.py`
- `src/knowledge_sdk/storage/pg_support.py`

Empirical identity of the packaged SQL: `migrations.apply()` records
`schema_migrations` version **5** (`schema-v5`). It is not a v6 or v7
baseline by itself. v6 and v7 were reached only through the official
`upgrade_v6` / `upgrade_v7` modules with `owned_nonproduction=True`.

## 4. P1-DBA-1 / 2 / 3 results

The runner `staging/scripts/p1_migration_drill.py` executed 2026-11-29
13:53:01–13:53:03 Asia/Shanghai (started `2026-11-29T05:53:01Z`, finished
`2026-11-29T05:53:03Z`) and exited 0. Migrations ran as `knowledgeos_staging`
(NOSUPERUSER, NOBYPASSRLS). Full-baseline `pg_dump` / inventory / restore
used the isolated instance bootstrap role so FORCE RLS would not hide
tenant rows. Fixture data is fictional only (`tenant_alpha`, `tenant_beta`).

### P1-DBA-1 — v5 load, synthetic fixtures, v6 baseline, dump/restore

1. `migrations.apply()` → `status.version=5`, `missing_tables=[]`.
2. Synthetic fixtures loaded (v5-compatible, before v6, so official
   `version_id` backfill was exercised):
   - tenants `tenant_alpha`, `tenant_beta`
   - principals: admin + employee per tenant (`user_alpha_admin`,
     `user_alpha_employee`, `user_beta_admin`, `user_beta_employee`)
   - knowledge bases `kb_alpha_main`, `kb_beta_main`
   - documents `doc_alpha_handbook`, `doc_beta_handbook` (version 1)
3. Official `upgrade_v6(..., owned_nonproduction=True)` duration
   **0.017108 s** → `status.version=6`, `missing_tables=[]`.
4. v6 baseline inventory (superuser counts on this Staging instance):
   - `schema_migrations`: version 5 `schema-v5`, version 6 `schema-v6-nonproduction`
   - 32 tables, 55 indexes, 30 RLS policies
   - `ENABLE` + `FORCE ROW LEVEL SECURITY` on 30 tenant tables
   - No RLS on `resource_directory` and `schema_migrations` (matches packaged
     `migrations.apply`, which excludes `resource_directory` from tenant RLS)
   - Non-zero row counts: `knowledge_bases=2`, `kb_members=4`,
     `identity_principals=4`, `documents=2`, `document_versions=2`,
     `resource_directory=8`, `schema_migrations=2`
5. Full custom-format `pg_dump` to gitignored `staging/.local/dumps/v6_baseline.dump`:
   - 78648 bytes
   - SHA-256 `f3a881c57a61288564f9591dc30d722780352d373483de6cdc1cde9579039d0f`
6. Temporary database `knowledgeos_v21_staging_restore` was created in this
   same Staging Postgres instance (not a pre-existing host container).
   `pg_restore` exit code **0**. Restore inventory matched the v6 baseline
   (`inventories_match=true`, `restore_schema_version=6`). The temporary
   restore database was dropped after the successful compare.

### P1-DBA-2 — guarded v7 forward, FORCE RLS, idempotent rerun

Session guardrails immediately before official `upgrade_v7`:
`statement_timeout=60s` (PostgreSQL displayed `1min`) and `lock_timeout=5s`.
The official module also sets transaction-local `lock_timeout=5s` and takes
`pg_advisory_xact_lock(hashtext('knowledge-sdk:migrations'))`.

First `upgrade_v7(..., owned_nonproduction=True)`:

- duration **0.083458 s**
- lock-wait monitor: 50 ms sampling, 2 samples during the short upgrade,
  0 samples observed with an ungranted lock or `wait_event_type=Lock`,
  **peak lock wait 0.0 s**, monitor error `null`
- `status.version=7`, `missing_tables=[]`, inventory `schema_version=7`
- official `NEW_TABLES` all present (`official_new_tables_present=true`)
- new tables (19): `ks_v7_agent_profile`, `ks_v7_asset`, `ks_v7_deny`,
  `ks_v7_external`, `ks_v7_favorite`, `ks_v7_grant`, `ks_v7_handover`,
  `ks_v7_handover_approval`, `ks_v7_kb`, `ks_v7_meta`, `ks_v7_org_team`,
  `ks_v7_outbox`, `ks_v7_principal`, `ks_v7_security_event`, `ks_v7_share`,
  `ks_v7_space`, `ks_v7_space_member`, `ks_v7_tenant`, `ks_v7_tombstone`
- new function: `ks_v7_home_immutable`
- new trigger: `ks_v7_kb.ks_v7_home_immutable`
- 21 new indexes (primary/unique keys on the v7 tables)

FORCE ROW LEVEL SECURITY cross-tenant probes, using the non-superuser
NOBYPASSRLS role `knowledgeos_staging`:

| Probe | alpha sees alpha | alpha sees beta | beta sees alpha | beta sees beta | empty GUC rows | cross-tenant insert | SQLSTATE |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `knowledge_bases` (`org_id`) | 1 | 0 | 0 | 1 | 0 | rejected | `42501` |
| `ks_v7_tenant` (`tenant_id`) | 1 | 0 | 0 | 1 | 0 | rejected | `42501` |

`all_probes_passed=true`.

Second official `upgrade_v7` on the same database:

- duration **0.021678 s**
- process exit code **0**
- `status.version=7`, `missing_tables=[]`
- **zero drift** versus the catalog fingerprint taken after the first
  upgrade and the RLS seed (`zero_drift=true`)

### P1-DBA-3 — official rollback RTO and second forward ready

Official rollback is `migration_v7.rollback_v7` (structural drop of `ks_v7_*`
objects and `DELETE FROM schema_migrations WHERE version=7`; the module
states it does not restore historical security state). That official
function was executed; a dump-restore was used only for the v6 baseline
verification above, not as a substitute v7 rollback.

- returned schema version **6**
- inventory schema version **6**
- no `ks_v7_*` tables remaining
- catalog fingerprint **matched the pre-upgrade v6 baseline**
- RTO **0.023945 s**

Final official `upgrade_v7` again:

- duration **0.079982 s**
- `status.version=7`, `missing_tables=[]`
- `stable_ready_schema_version_7=true`

Post-drill verification at 13:53:55 Asia/Shanghai (still on the running
Staging instance):

- `schema_migrations`: 5 `schema-v5`, 6 `schema-v6-nonproduction`,
  7 `schema-v7-core-isolation-branch`
- all 19 `ks_v7_*` tables have `relrowsecurity=true` and
  `relforcerowsecurity=true`
- v6 fixture counts unchanged: `knowledge_bases=2`, `kb_members=4`,
  `identity_principals=4`, `documents=2`, `document_versions=2`,
  `resource_directory=8`
- `schema_migrations=3`
- `ks_v7_meta=3` with values `schema_version=7`,
  `schema_v7_prod_migration_authorized=false`,
  `formal_t01_t27_accepted=false`
- `ks_v7_tenant=0` — expected: the two v7 tenant rows inserted only for
  the RLS probe were removed by official `rollback_v7`, and official
  `upgrade_v7` reseeds only `ks_v7_meta`. v6 synthetic tenants remain
  in the v6 tables. Team A/B may need to load v7-domain rows after they
  receive a join order.

## 5. Push verification

Recorded immediately before and after the push in the accompanying
operator notes (this file itself is hashed in `SHA256SUMS.txt` except
that checksums file). Pre-push checks required:

- remote still `private=true`
- `git ls-files` contains no `.env`, `.env.staging`, dump, `sql.gz`,
  `bak`, `pem`, or `key` files
- tracked file content scan finds no live password or DSN

## 6. Staging endpoints for Team A/B (await join order)

Keep the stack running. Do not tear it down.

- Postgres: `127.0.0.1:55432`, database `knowledgeos_v21_staging`,
  role `knowledgeos_staging` (NOSUPERUSER, NOBYPASSRLS)
- Qdrant HTTP: `127.0.0.1:16333` (version 1.20.2)
- Credentials are only in the gitignored local file `staging/.env.staging`
  on this host. They are not included in this report.

## 7. Incomplete items / residual risks

- None of the authorized P1-C0 / P1-C1 / P1-DBA-1 / P1-DBA-2 / P1-DBA-3
  drill steps failed.
- The GitHub account used for the ops repository still has `admin`/`push`
  on the two product repositories (previously disclosed). That write
  capability was not used and remains unauthorized.
- Lock-wait peak is reported as 0.0 s from 2 samples over an 0.083 s
  upgrade on an idle Staging database. This is the measured sample, not
  a claim about production lock behavior.
- Pre-existing host containers, including `valnor-postgres`,
  `ownership-os-db`, `knowledge-sdk-ollama`, `openbot-prerelease-t22`,
  and a container named `qdrant` on the default port, were left running
  and were not used.
