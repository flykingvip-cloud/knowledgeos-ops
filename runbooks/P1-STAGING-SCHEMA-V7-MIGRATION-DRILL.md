# P1 Staging Schema v7 migration and rollback drill

Authority: `AUTH-V21-P1-TEAM-C-BOOTSTRAP-AND-MIGRATION-DRILL` (总览-01I).
Applies only to the isolated Docker project `knowledgeos-v21-staging` on
loopback ports `127.0.0.1:55432` and `127.0.0.1:16333`.
`schema_v7_prod_migration_authorized` remains false.

## Preconditions

1. `flykingvip-cloud/knowledgeos-ops` is Private.
2. Product repositories are consumed read-only at the SHAs in
   `pinned-releases/v2.1-freeze.json`. Do not add those remotes to this repo.
3. Pre-existing host containers are left untouched. Do not connect to, inspect
   data in, restart, stop, or reuse volumes of any container outside this project.
4. `staging/.env.staging` exists locally (gitignored) with generated passwords.
5. A hash-verified copy of knowledge-sdk `@2028de561b461f8164714121e060067b374207a8`
   is unpacked under gitignored `staging/.local/vendor/` (no product `git remote`).

## Official entry points (pinned tree only)

| Step | Official module |
| --- | --- |
| Schema load (records version 5) | `knowledge_sdk.storage.migrations.apply` |
| v5 → v6 | `migration_v6.upgrade_v6(store, owned_nonproduction=True)` |
| v6 → v7 | `migration_v7.upgrade_v7(store, owned_nonproduction=True)` |
| v7 → v6 structural rollback | `migration_v7.rollback_v7(store, owned_nonproduction=True)` |

`postgres_schema.sql` is the packaged v5 catalog. Calling it a "v6 baseline"
is only valid after `upgrade_v6` succeeds. Do not invent v8/v9 DDL.

## Drill sequence

1. Verify `postgres_schema.sql` SHA-256 equals
   `30a218734fe49bc4b7625b215603f8d85a63da4742bdddfecfe0fa869d338a6e`.
2. Start compose, wait until both healthchecks are healthy, confirm loopback
   binds and that pre-existing containers were not modified.
3. Apply v5 via official `migrations.apply`, load synthetic fixtures, then
   run official `upgrade_v6`. Record the v6 catalog/index/RLS/row-count baseline.
4. `pg_dump` the v6 baseline to `staging/.local/dumps/` (gitignored). Restore
   into a temporary database `knowledgeos_v21_staging_restore` in this same
   Staging instance (never into a pre-existing host container) and compare.
5. Run official `upgrade_v7` with session `statement_timeout=60s` and the
   module's own transaction `lock_timeout=5s`. Record duration, peak lock wait,
   new objects, `schema_version=7`, and FORCE RLS cross-tenant denials.
6. Re-run `upgrade_v7` and confirm exit status 0 with zero drift.
7. Run official `rollback_v7`, compare with the v6 baseline, record RTO, then
   run `upgrade_v7` again so Staging is stably at schema version 7.

## Guardrails

- App/migration role is `NOSUPERUSER` and `NOBYPASSRLS`.
- Full-baseline dump/inventory uses the local bootstrap superuser on this
  isolated instance only, because FORCE RLS would otherwise hide tenant rows.
- Never print or commit passwords, tokens, or full connection strings.
