#!/usr/bin/env python3
"""P1 Schema v7 migration/rollback drill against isolated knowledgeos-v21-staging.

Uses official knowledge-sdk@2028de56 modules only for DDL. Does not print
secrets or DSNs. Writes measured evidence JSON under a gitignored local dir.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

EXPECTED_SCHEMA_SHA256 = "30a218734fe49bc4b7625b215603f8d85a63da4742bdddfecfe0fa869d338a6e"
EXPECTED_SCHEMA_BYTES = 10550
PINNED_COMMIT = "2028de561b461f8164714121e060067b374207a8"
STAGING_DB = "knowledgeos_v21_staging"
RESTORE_DB = "knowledgeos_v21_staging_restore"


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_env(path: Path):
    values = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip()
    return values


def require_keys(env, keys):
    missing = [k for k in keys if not env.get(k)]
    if missing:
        raise SystemExit("missing env keys: " + ",".join(missing))


def make_dsn(env, user_key, password_key, dbname, host="127.0.0.1", port=None):
    port = str(port or env.get("POSTGRES_HOST_PORT", "55432"))
    # libpq keyword form; never logged.
    return "host={host} port={port} dbname={db} user={user} password={password} sslmode=disable".format(
        host=host,
        port=port,
        db=dbname,
        user=env[user_key],
        password=env[password_key],
    )


def sha256_file(path: Path):
    data = path.read_bytes()
    return len(data), hashlib.sha256(data).hexdigest()


def connect(psycopg, dsn, autocommit=True):
    return psycopg.connect(dsn, autocommit=autocommit, connect_timeout=10)


def fetchall(conn, sql, args=None):
    with conn.cursor() as cur:
        cur.execute(sql, args or ())
        return cur.fetchall() if cur.description else []


def inventory(conn):
    tables = fetchall(
        conn,
        """
        SELECT c.relname,
               c.relrowsecurity,
               c.relforcerowsecurity,
               COALESCE(s.n_live_tup, 0)
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        LEFT JOIN pg_stat_user_tables s ON s.relid = c.oid
        WHERE n.nspname = current_schema()
          AND c.relkind = 'r'
        ORDER BY c.relname
        """,
    )
    exact_counts = {}
    for name, *_rest in tables:
        exact_counts[name] = fetchall(conn, 'SELECT COUNT(*) FROM "{}"'.format(name.replace('"', '""')))[0][0]
    indexes = fetchall(
        conn,
        """
        SELECT indexname, tablename, indexdef
        FROM pg_indexes
        WHERE schemaname = current_schema()
        ORDER BY tablename, indexname
        """,
    )
    policies = fetchall(
        conn,
        """
        SELECT schemaname, tablename, policyname, cmd, qual, with_check
        FROM pg_policies
        WHERE schemaname = current_schema()
        ORDER BY tablename, policyname
        """,
    )
    functions = fetchall(
        conn,
        """
        SELECT p.proname
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = current_schema()
        ORDER BY p.proname
        """,
    )
    triggers = fetchall(
        conn,
        """
        SELECT tgname, relname
        FROM pg_trigger t
        JOIN pg_class c ON c.oid = t.tgrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = current_schema() AND NOT t.tgisinternal
        ORDER BY relname, tgname
        """,
    )
    versions = []
    table_names = {row[0] for row in tables}
    if "schema_migrations" in table_names:
        versions = [
            {"version": r[0], "name": r[1]}
            for r in fetchall(conn, "SELECT version, name FROM schema_migrations ORDER BY version")
        ]
        max_version = fetchall(conn, "SELECT COALESCE(MAX(version),0) FROM schema_migrations")[0][0]
    else:
        max_version = 0
    return {
        "schema_version": max_version,
        "schema_migrations": versions,
        "tables": [
            {
                "name": name,
                "row_security": bool(rls),
                "force_row_security": bool(force),
                "row_count": exact_counts[name],
            }
            for name, rls, force, _est in tables
        ],
        "indexes": [{"name": r[0], "table": r[1], "def": r[2]} for r in indexes],
        "policies": [
            {
                "table": r[1],
                "policy": r[2],
                "cmd": r[3],
                "qual": r[4],
                "with_check": r[5],
            }
            for r in policies
        ],
        "functions": [r[0] for r in functions],
        "triggers": [{"name": r[0], "table": r[1]} for r in triggers],
        "table_names": sorted(table_names),
        "row_counts": exact_counts,
    }


def catalog_fingerprint(inv):
    return {
        "schema_version": inv["schema_version"],
        "schema_migrations": inv["schema_migrations"],
        "tables": [
            {
                "name": t["name"],
                "row_security": t["row_security"],
                "force_row_security": t["force_row_security"],
                "row_count": t["row_count"],
            }
            for t in inv["tables"]
        ],
        "index_names": sorted(i["name"] for i in inv["indexes"]),
        "policies": [
            {"table": p["table"], "policy": p["policy"], "cmd": p["cmd"], "qual": p["qual"], "with_check": p["with_check"]}
            for p in inv["policies"]
        ],
        "functions": inv["functions"],
        "triggers": inv["triggers"],
    }


def diff_fingerprints(a, b):
    if a == b:
        return []
    return ["fingerprint_mismatch"]


class LockMonitor:
    def __init__(self, psycopg, dsn):
        self.psycopg = psycopg
        self.dsn = dsn
        self.peak_wait_seconds = 0.0
        self.samples = 0
        self.lock_samples = 0
        self._stop = threading.Event()
        self._thread = None
        self.error = None

    def start(self):
        self._thread = threading.Thread(target=self._run, name="lock-monitor", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _run(self):
        try:
            conn = connect(self.psycopg, self.dsn)
            try:
                while not self._stop.is_set():
                    waits = fetchall(
                        conn,
                        """
                        SELECT
                          COALESCE(EXTRACT(EPOCH FROM (now() - waitstart)), 0)
                        FROM pg_locks
                        WHERE NOT granted AND waitstart IS NOT NULL
                        """,
                    )
                    activity = fetchall(
                        conn,
                        """
                        SELECT EXTRACT(EPOCH FROM (now() - state_change))
                        FROM pg_stat_activity
                        WHERE datname = current_database()
                          AND wait_event_type = 'Lock'
                          AND pid <> pg_backend_pid()
                        """,
                    )
                    self.samples += 1
                    peak = 0.0
                    if waits:
                        peak = max(peak, max(float(r[0]) for r in waits))
                        self.lock_samples += 1
                    if activity:
                        peak = max(peak, max(float(r[0] or 0) for r in activity))
                        self.lock_samples += 1
                    if peak > self.peak_wait_seconds:
                        self.peak_wait_seconds = peak
                    self._stop.wait(0.05)
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001 — record and continue; do not leak DSN
            self.error = type(exc).__name__


def rls_cross_tenant_probe(conn, table, id_col, alpha_id, beta_id, tenant_col_is_org=True):
    """Return measured visibility/write results. conn is the non-superuser role."""
    results = {}
    id_filter = '{col} = %s'.format(col=id_col)
    with conn.cursor() as cur:
        cur.execute("SELECT set_config('app.current_org_id', %s, false)", ("tenant_alpha",))
        cur.execute("SELECT COUNT(*) FROM {t} WHERE {f}".format(t=table, f=id_filter), (alpha_id,))
        results["alpha_scope_sees_alpha"] = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM {t} WHERE {f}".format(t=table, f=id_filter), (beta_id,))
        results["alpha_scope_sees_beta"] = cur.fetchone()[0]
        cur.execute("SELECT set_config('app.current_org_id', %s, false)", ("tenant_beta",))
        cur.execute("SELECT COUNT(*) FROM {t} WHERE {f}".format(t=table, f=id_filter), (alpha_id,))
        results["beta_scope_sees_alpha"] = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM {t} WHERE {f}".format(t=table, f=id_filter), (beta_id,))
        results["beta_scope_sees_beta"] = cur.fetchone()[0]
        cur.execute("SELECT set_config('app.current_org_id', '', false)")
        cur.execute("SELECT COUNT(*) FROM {t}".format(t=table))
        results["empty_guc_row_count"] = cur.fetchone()[0]
        # Cross-tenant write should be rejected by WITH CHECK.
        cur.execute("SELECT set_config('app.current_org_id', %s, false)", ("tenant_alpha",))
        rejected = False
        error_code = None
        try:
            if table == "knowledge_bases":
                cur.execute(
                    "INSERT INTO knowledge_bases(kb_id, org_id, data) VALUES (%s, %s, %s)",
                    ("kb_should_be_rejected", "tenant_beta", '{"synthetic":true}'),
                )
            elif table == "ks_v7_tenant":
                cur.execute(
                    "INSERT INTO ks_v7_tenant(tenant_id, tenant_kind) VALUES (%s, %s)",
                    ("tenant_beta_should_be_rejected", "enterprise"),
                )
            conn.rollback() if not conn.autocommit else None
        except Exception as exc:
            rejected = True
            error_code = getattr(exc, "sqlstate", None) or type(exc).__name__
            if not conn.autocommit:
                conn.rollback()
            else:
                # autocommit: the failed statement aborted nothing persistent
                pass
        results["cross_tenant_insert_rejected"] = rejected
        results["cross_tenant_insert_sqlstate_or_type"] = error_code
        cur.execute("SELECT set_config('app.current_org_id', '', false)")
    results["isolation_ok"] = (
        results["alpha_scope_sees_alpha"] >= 1
        and results["alpha_scope_sees_beta"] == 0
        and results["beta_scope_sees_alpha"] == 0
        and results["beta_scope_sees_beta"] >= 1
        and results["empty_guc_row_count"] == 0
        and results["cross_tenant_insert_rejected"] is True
    )
    return results


def docker_exec(container, args, check=True):
    import subprocess

    cmd = ["docker", "exec", container, *args]
    # Secrets are not passed on this argv.
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise SystemExit("docker exec failed rc={0} stderr={1}".format(proc.returncode, (proc.stderr or "")[:500]))
    return proc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--vendor-src", required=True, help="Unpacked knowledge-sdk pin with src/")
    parser.add_argument("--local-dir", required=True, help="Gitignored local evidence directory")
    args = parser.parse_args()

    env = load_env(Path(args.env_file))
    require_keys(env, ["POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "STAGING_APP_USER", "STAGING_APP_PASSWORD", "POSTGRES_HOST_PORT"])
    if env["POSTGRES_DB"] != STAGING_DB:
        raise SystemExit("refusing to run: POSTGRES_DB is not knowledgeos_v21_staging")

    vendor = Path(args.vendor_src).resolve()
    schema_path = vendor / "src" / "knowledge_sdk" / "storage" / "postgres_schema.sql"
    size, digest = sha256_file(schema_path)
    if size != EXPECTED_SCHEMA_BYTES or digest != EXPECTED_SCHEMA_SHA256:
        raise SystemExit("postgres_schema.sql hash/size mismatch: size={0} sha256={1}".format(size, digest))

    sys.path.insert(0, str(vendor / "src"))
    import psycopg
    from knowledge_sdk.storage.migrations import apply, status
    from knowledge_sdk.storage.migration_v6 import upgrade_v6, validate_v6
    from knowledge_sdk.storage.migration_v7 import upgrade_v7, rollback_v7, validate_v7, NEW_TABLES
    from knowledge_sdk.storage.postgres_store import PostgresStore

    # Import fixtures without making staging a package requirement.
    fixtures_path = Path(__file__).resolve().parents[1] / "synthetic-fixtures"
    sys.path.insert(0, str(fixtures_path))
    from load_synthetic_fixtures import load_fixtures, TENANTS

    local_dir = Path(args.local_dir)
    dump_dir = local_dir / "dumps"
    evidence_dir = local_dir / "evidence"
    dump_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)

    admin_dsn = make_dsn(env, "POSTGRES_USER", "POSTGRES_PASSWORD", STAGING_DB)
    app_dsn = make_dsn(env, "STAGING_APP_USER", "STAGING_APP_PASSWORD", STAGING_DB)
    report = {
        "started_at_utc": utc_now(),
        "pinned_knowledge_sdk": PINNED_COMMIT,
        "postgres_schema_sql": {
            "path": "src/knowledge_sdk/storage/postgres_schema.sql",
            "bytes": size,
            "sha256": digest,
        },
        "files_used": [
            "src/knowledge_sdk/storage/postgres_schema.sql",
            "src/knowledge_sdk/storage/migrations.py",
            "src/knowledge_sdk/storage/migration_v6.py",
            "src/knowledge_sdk/storage/migration_v7.py",
            "src/knowledge_sdk/storage/postgres_store.py",
            "src/knowledge_sdk/storage/pg_support.py",
            "staging/synthetic-fixtures/load_synthetic_fixtures.py",
        ],
        "database": STAGING_DB,
        "host": "127.0.0.1",
        "port": int(env["POSTGRES_HOST_PORT"]),
        "steps": {},
    }

    # P1-DBA-1: apply v5, fixtures, upgrade_v6
    store = PostgresStore(app_dsn, enable_rls=True, migrate=True)
    try:
        v5_status = status(store.db)
        report["steps"]["apply_v5"] = {"status": v5_status}
        if v5_status.get("version") != 5:
            raise SystemExit("expected schema version 5 after migrations.apply, got {0}".format(v5_status))

        app_conn = connect(psycopg, app_dsn)
        try:
            fixture_summary = load_fixtures(app_conn)
        finally:
            app_conn.close()
        report["steps"]["fixtures"] = fixture_summary

        t0 = time.perf_counter()
        upgrade_v6(store, owned_nonproduction=True)
        v6_upgrade_seconds = time.perf_counter() - t0
        validate_v6(store)
        v6_status = status(store.db)
        if v6_status.get("version") != 6:
            raise SystemExit("expected schema version 6 after upgrade_v6, got {0}".format(v6_status))
        report["steps"]["upgrade_v6"] = {
            "status": v6_status,
            "duration_seconds": round(v6_upgrade_seconds, 6),
        }
    finally:
        store.close()

    admin = connect(psycopg, admin_dsn)
    try:
        baseline = inventory(admin)
        report["steps"]["v6_baseline_inventory"] = catalog_fingerprint(baseline)
        if baseline["schema_version"] != 6:
            raise SystemExit("baseline inventory schema_version is not 6")
    finally:
        admin.close()

    dump_path = "/dumps/v6_baseline.dump"
    docker_exec(
        "knowledgeos-v21-staging-postgres",
        ["pg_dump", "-U", env["POSTGRES_USER"], "-d", STAGING_DB, "-Fc", "-f", dump_path],
    )
    local_dump = dump_dir / "v6_baseline.dump"
    dump_size, dump_sha = sha256_file(local_dump)
    report["steps"]["v6_pg_dump"] = {
        "container_path": dump_path,
        "bytes": dump_size,
        "sha256": dump_sha,
    }

    # Temporary restore database in the same Staging instance.
    admin = connect(psycopg, make_dsn(env, "POSTGRES_USER", "POSTGRES_PASSWORD", "postgres"))
    try:
        exists = fetchall(admin, "SELECT 1 FROM pg_database WHERE datname = %s", (RESTORE_DB,))
        if exists:
            # Isolated staging only; terminate restore-db sessions then drop.
            fetchall(
                admin,
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                (RESTORE_DB,),
            )
            fetchall(admin, "DROP DATABASE {}".format(RESTORE_DB))
        fetchall(admin, "CREATE DATABASE {} OWNER {}".format(RESTORE_DB, env["STAGING_APP_USER"]))
    finally:
        admin.close()

    restore_proc = docker_exec(
        "knowledgeos-v21-staging-postgres",
        ["pg_restore", "-U", env["POSTGRES_USER"], "-d", RESTORE_DB, "--clean", "--if-exists", dump_path],
        check=False,
    )
    restore_ok = restore_proc.returncode in (0, 1)  # 1 can be benign warnings; we compare inventories
    restore_admin = connect(psycopg, make_dsn(env, "POSTGRES_USER", "POSTGRES_PASSWORD", RESTORE_DB))
    try:
        restored = inventory(restore_admin)
    finally:
        restore_admin.close()
    restore_fp = catalog_fingerprint(restored)
    baseline_fp = catalog_fingerprint(baseline)
    restore_match = restore_fp == baseline_fp
    report["steps"]["v6_restore_verification"] = {
        "restore_database": RESTORE_DB,
        "pg_restore_exit_code": restore_proc.returncode,
        "inventories_match": restore_match,
        "restore_schema_version": restored["schema_version"],
        "stderr_excerpt": (restore_proc.stderr or "")[:400],
    }
    if not restore_match:
        raise SystemExit("v6 baseline restore inventory did not match the source baseline")

    # P1-DBA-2 first forward migration
    # Session-level statement_timeout=60s around official upgrade_v7 (which sets lock_timeout=5s).
    store = PostgresStore(app_dsn, enable_rls=True, migrate=False)
    monitor = LockMonitor(psycopg, admin_dsn)
    try:
        store._execute("SELECT set_config('statement_timeout', '60s', false)")
        store._execute("SELECT set_config('lock_timeout', '5s', false)")
        timeouts = store._execute("SHOW statement_timeout") + store._execute("SHOW lock_timeout")
        monitor.start()
        t0 = time.perf_counter()
        upgrade_v7(store, owned_nonproduction=True)
        first_upgrade_seconds = time.perf_counter() - t0
        monitor.stop()
        validate_v7(store)
        v7_status = status(store.db)
    finally:
        monitor.stop()
        store.close()

    admin = connect(psycopg, admin_dsn)
    try:
        after_first = inventory(admin)
    finally:
        admin.close()
    new_tables = sorted(set(after_first["table_names"]) - set(baseline["table_names"]))
    new_indexes = sorted(set(i["name"] for i in after_first["indexes"]) - set(i["name"] for i in baseline["indexes"]))
    new_functions = sorted(set(after_first["functions"]) - set(baseline["functions"]))
    new_triggers = sorted(
        "{0}.{1}".format(t["table"], t["name"])
        for t in after_first["triggers"]
        if t not in baseline["triggers"]
    )
    report["steps"]["upgrade_v7_first"] = {
        "status": v7_status,
        "inventory_schema_version": after_first["schema_version"],
        "duration_seconds": round(first_upgrade_seconds, 6),
        "guardrails": {
            "statement_timeout": timeouts[0][0] if timeouts else None,
            "lock_timeout": timeouts[1][0] if len(timeouts) > 1 else None,
        },
        "lock_wait_peak_seconds": round(monitor.peak_wait_seconds, 6),
        "lock_monitor_samples": monitor.samples,
        "lock_monitor_wait_samples": monitor.lock_samples,
        "lock_monitor_error": monitor.error,
        "new_tables": new_tables,
        "new_indexes": new_indexes,
        "new_functions": new_functions,
        "new_triggers": new_triggers,
        "official_new_tables_present": sorted(NEW_TABLES) == sorted(t for t in new_tables if t.startswith("ks_v7_")),
    }
    if after_first["schema_version"] != 7:
        raise SystemExit("schema_version is not 7 after first upgrade_v7")

    # FORCE RLS probes on v6 org_id table and v7 tenant_id table.
    app_conn = connect(psycopg, app_dsn)
    try:
        v6_rls = rls_cross_tenant_probe(
            app_conn, "knowledge_bases", "kb_id", "kb_alpha_main", "kb_beta_main"
        )
        # Seed one v7 tenant row per synthetic tenant for isolation measurement.
        with app_conn.cursor() as cur:
            cur.execute("SELECT set_config('app.current_org_id', %s, false)", ("tenant_alpha",))
            cur.execute(
                "INSERT INTO ks_v7_tenant(tenant_id, tenant_kind) VALUES (%s, %s) "
                "ON CONFLICT (tenant_id) DO NOTHING",
                ("tenant_alpha", "enterprise"),
            )
            cur.execute("SELECT set_config('app.current_org_id', %s, false)", ("tenant_beta",))
            cur.execute(
                "INSERT INTO ks_v7_tenant(tenant_id, tenant_kind) VALUES (%s, %s) "
                "ON CONFLICT (tenant_id) DO NOTHING",
                ("tenant_beta", "enterprise"),
            )
            cur.execute("SELECT set_config('app.current_org_id', '', false)")
        v7_rls = rls_cross_tenant_probe(
            app_conn, "ks_v7_tenant", "tenant_id", "tenant_alpha", "tenant_beta"
        )
    finally:
        app_conn.close()
    report["steps"]["force_rls_probes"] = {
        "knowledge_bases_org_id": v6_rls,
        "ks_v7_tenant_tenant_id": v7_rls,
        "all_probes_passed": bool(v6_rls["isolation_ok"] and v7_rls["isolation_ok"]),
    }

    admin = connect(psycopg, admin_dsn)
    try:
        after_rls_seed = inventory(admin)
    finally:
        admin.close()

    # Idempotent second upgrade
    store = PostgresStore(app_dsn, enable_rls=True, migrate=False)
    try:
        store._execute("SELECT set_config('statement_timeout', '60s', false)")
        store._execute("SELECT set_config('lock_timeout', '5s', false)")
        t0 = time.perf_counter()
        upgrade_v7(store, owned_nonproduction=True)
        second_upgrade_seconds = time.perf_counter() - t0
        second_rc_equivalent = 0
        validate_v7(store)
        second_status = status(store.db)
    except Exception:
        second_rc_equivalent = 1
        raise
    finally:
        store.close()

    admin = connect(psycopg, admin_dsn)
    try:
        after_second = inventory(admin)
    finally:
        admin.close()
    first_fp = catalog_fingerprint(after_rls_seed)
    second_fp = catalog_fingerprint(after_second)
    report["steps"]["upgrade_v7_idempotent_rerun"] = {
        "status": second_status,
        "duration_seconds": round(second_upgrade_seconds, 6),
        "exit_code": second_rc_equivalent,
        "zero_drift": first_fp == second_fp,
    }
    if first_fp != second_fp:
        raise SystemExit("idempotent rerun drifted from the first upgrade_v7 catalog")

    # P1-DBA-3 rollback RTO and second forward
    store = PostgresStore(app_dsn, enable_rls=True, migrate=False)
    try:
        store._execute("SELECT set_config('statement_timeout', '60s', false)")
        store._execute("SELECT set_config('lock_timeout', '5s', false)")
        t0 = time.perf_counter()
        rolled_version = rollback_v7(store, owned_nonproduction=True)
        rollback_seconds = time.perf_counter() - t0
    finally:
        store.close()
    admin = connect(psycopg, admin_dsn)
    try:
        after_rollback = inventory(admin)
    finally:
        admin.close()
    # Rollback is structural to v6; v7 tables gone. Fixture v6 row counts should match baseline.
    # ks_v7 rows inserted during RLS probe are dropped, so compare after removing v7 objects from expectation.
    rollback_fp = catalog_fingerprint(after_rollback)
    report["steps"]["rollback_v7"] = {
        "returned_schema_version": rolled_version,
        "inventory_schema_version": after_rollback["schema_version"],
        "rto_seconds": round(rollback_seconds, 6),
        "matches_v6_baseline": rollback_fp == baseline_fp,
        "v7_tables_remaining": [t for t in after_rollback["table_names"] if t.startswith("ks_v7_")],
    }
    if rolled_version != 6 or after_rollback["schema_version"] != 6 or rollback_fp != baseline_fp:
        raise SystemExit("rollback_v7 did not restore the measured v6 baseline")

    store = PostgresStore(app_dsn, enable_rls=True, migrate=False)
    try:
        store._execute("SELECT set_config('statement_timeout', '60s', false)")
        store._execute("SELECT set_config('lock_timeout', '5s', false)")
        t0 = time.perf_counter()
        upgrade_v7(store, owned_nonproduction=True)
        third_upgrade_seconds = time.perf_counter() - t0
        validate_v7(store)
        ready_status = status(store.db)
    finally:
        store.close()
    admin = connect(psycopg, admin_dsn)
    try:
        ready = inventory(admin)
        # Confirm non-superuser / nobypassrls of app role
        role_flags = fetchall(
            admin,
            "SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = %s",
            (env["STAGING_APP_USER"],),
        )
    finally:
        admin.close()
    report["steps"]["upgrade_v7_ready"] = {
        "status": ready_status,
        "inventory_schema_version": ready["schema_version"],
        "duration_seconds": round(third_upgrade_seconds, 6),
        "app_role": {
            "name": role_flags[0][0] if role_flags else None,
            "rolsuper": bool(role_flags[0][1]) if role_flags else None,
            "rolbypassrls": bool(role_flags[0][2]) if role_flags else None,
        },
        "stable_ready_schema_version_7": ready["schema_version"] == 7,
    }
    if ready["schema_version"] != 7:
        raise SystemExit("staging is not at schema_version=7 after the final forward migration")

    # Drop temporary restore DB after successful compare, to avoid A/B confusion.
    admin = connect(psycopg, make_dsn(env, "POSTGRES_USER", "POSTGRES_PASSWORD", "postgres"))
    try:
        fetchall(
            admin,
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
            (RESTORE_DB,),
        )
        fetchall(admin, "DROP DATABASE IF EXISTS {}".format(RESTORE_DB))
        report["steps"]["restore_database_dropped"] = True
    finally:
        admin.close()

    report["finished_at_utc"] = utc_now()
    evidence_path = evidence_dir / "p1_migration_drill_evidence.json"
    evidence_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"ok": True, "evidence": str(evidence_path), "schema_version": 7}, sort_keys=True))


if __name__ == "__main__":
    main()
