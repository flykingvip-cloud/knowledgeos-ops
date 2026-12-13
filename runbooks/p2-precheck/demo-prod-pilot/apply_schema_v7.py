#!/usr/bin/env python3
"""Apply frozen Schema v7 to isolated knowledgeos_pharma_uat on 127.0.0.1:55434.

Uses official knowledge-sdk@28cd6473 modules only:
  migrations.apply (records version 5)
  upgrade_v6(..., owned_nonproduction=True)
  upgrade_v7(..., owned_nonproduction=True)

Hard-refuses official Staging port 55432 and database knowledgeos_v21_staging.
Does not invent DDL. Never prints secrets or DSNs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
EXPECTED_SCHEMA_SHA256 = "30a218734fe49bc4b7625b215603f8d85a63da4742bdddfecfe0fa869d338a6e"
EXPECTED_SCHEMA_BYTES = 10550
PINNED_COMMIT = "28cd6473ec241c14a4d0993116164555b60b4ced"
PILOT_DB = "knowledgeos_pharma_uat"
PILOT_PORT = 55434
PILOT_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
OFFICIAL_DB = "knowledgeos_v21_staging"
OFFICIAL_PORT = 55432
DEFAULT_VENDOR = (
    Path(__file__).resolve().parents[3]
    / "staging"
    / ".local"
    / "vendor"
    / "knowledge-sdk-28cd6473ec241c14a4d0993116164555b60b4ced"
)


def stamp() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S %Z")


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val
    return values


def require_keys(env: dict[str, str], keys: list[str]) -> None:
    missing = [k for k in keys if not env.get(k)]
    if missing:
        raise SystemExit("missing env keys: " + ",".join(missing))


def refuse_official(host: str, port: int, database: str) -> None:
    host_n = (host or "").strip().lower()
    if host_n.startswith("[") and host_n.endswith("]"):
        host_n = host_n[1:-1]
    db = (database or "").strip()
    if db == OFFICIAL_DB or OFFICIAL_DB in db:
        raise SystemExit("REFUSED: will not apply schema to official Staging database name.")
    if port == OFFICIAL_PORT:
        raise SystemExit("REFUSED: will not apply schema on official Staging port 55432.")
    blob = " ".join([host_n, str(port), db]).lower()
    if "55432" in blob and any(h in blob for h in ("127.0.0.1", "localhost", "::1")):
        raise SystemExit("REFUSED: target points at official Staging 127.0.0.1:55432.")


def require_pilot(host: str, port: int, database: str) -> None:
    refuse_official(host, port, database)
    host_n = (host or "").strip().lower()
    if host_n.startswith("[") and host_n.endswith("]"):
        host_n = host_n[1:-1]
    if host_n not in PILOT_HOSTS:
        raise SystemExit("REFUSED: host must be loopback.")
    if port != PILOT_PORT:
        raise SystemExit("REFUSED: port must be 55434 (Daniel 5-port lock).")
    if database != PILOT_DB:
        raise SystemExit("REFUSED: database must be knowledgeos_pharma_uat.")


def sha256_file(path: Path) -> tuple[int, str]:
    data = path.read_bytes()
    return len(data), hashlib.sha256(data).hexdigest()


def make_dsn(host: str, port: int, database: str, user: str, password: str) -> str:
    return "host={host} port={port} dbname={db} user={user} password={password} sslmode=disable".format(
        host=host, port=port, db=database, user=user, password=password
    )


def meta_rows(psycopg, dsn: str) -> list[tuple[str, str, str]]:
    conn = psycopg.connect(dsn, autocommit=True, connect_timeout=10)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT tenant_id, key, value FROM ks_v7_meta ORDER BY tenant_id, key")
            return [(str(a), str(b), str(c)) for a, b, c in cur.fetchall()]
    finally:
        conn.close()


def migrations_rows(psycopg, dsn: str) -> list[tuple[int, str]]:
    conn = psycopg.connect(dsn, autocommit=True, connect_timeout=10)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT version, name FROM schema_migrations ORDER BY version")
            return [(int(a), str(b)) for a, b in cur.fetchall()]
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True, help="gitignored pilot env file")
    parser.add_argument("--vendor-src", default=str(DEFAULT_VENDOR), help="Unpacked knowledge-sdk pin with src/")
    parser.add_argument("--evidence", help="optional evidence JSON path (gitignored)")
    args = parser.parse_args()

    env_path = Path(args.env_file).expanduser().resolve()
    if not env_path.is_file():
        raise SystemExit("env file not found")
    env = load_env(env_path)
    require_keys(env, ["POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "PILOT_APP_USER", "PILOT_APP_PASSWORD", "POSTGRES_HOST_PORT"])

    host = "127.0.0.1"
    port = int(env.get("POSTGRES_HOST_PORT") or PILOT_PORT)
    database = env["POSTGRES_DB"]
    require_pilot(host, port, database)

    vendor = Path(args.vendor_src).resolve()
    schema_path = vendor / "src" / "knowledge_sdk" / "storage" / "postgres_schema.sql"
    size, digest = sha256_file(schema_path)
    if size != EXPECTED_SCHEMA_BYTES or digest != EXPECTED_SCHEMA_SHA256:
        raise SystemExit("postgres_schema.sql hash/size mismatch: size={0} sha256={1}".format(size, digest))

    sys.path.insert(0, str(vendor / "src"))
    import psycopg
    from knowledge_sdk.storage.migrations import status
    from knowledge_sdk.storage.migration_v6 import upgrade_v6, validate_v6
    from knowledge_sdk.storage.migration_v7 import upgrade_v7, validate_v7
    from knowledge_sdk.storage.postgres_store import PostgresStore

    app_dsn = make_dsn(host, port, database, env["PILOT_APP_USER"], env["PILOT_APP_PASSWORD"])
    admin_dsn = make_dsn(host, port, database, env["POSTGRES_USER"], env["POSTGRES_PASSWORD"])
    evidence = {
        "captured_at": stamp(),
        "pinned_knowledge_sdk": PINNED_COMMIT,
        "postgres_schema_sql": {
            "path": "src/knowledge_sdk/storage/postgres_schema.sql",
            "bytes": size,
            "sha256": digest,
        },
        "target": {"host": host, "port": port, "database": database, "container": "knowledgeos-pharma-pilot-postgres"},
        "official_staging_refused": True,
        "schema_v7_prod_migration_authorized": False,
        "owned_nonproduction": True,
        "steps": {},
    }

    print("[{0}] verified postgres_schema.sql sha256={1} bytes={2}".format(stamp(), digest, size))
    print("[{0}] applying official v5/v6/v7 to isolated pilot knowledgeos_pharma_uat on 127.0.0.1:55434".format(stamp()))

    store = PostgresStore(app_dsn, enable_rls=True, migrate=True)
    try:
        v5_status = status(store.db)
        evidence["steps"]["apply_v5"] = {"version": v5_status.get("version"), "missing_tables": v5_status.get("missing_tables")}
        print("[{0}] apply_v5 version={1}".format(stamp(), v5_status.get("version")))
        if v5_status.get("version") not in (5, 6, 7):
            raise SystemExit("expected schema version 5+ after migrations.apply, got {0}".format(v5_status))

        if v5_status.get("version") < 6:
            upgrade_v6(store, owned_nonproduction=True)
        validate_v6(store)
        v6_status = status(store.db)
        evidence["steps"]["upgrade_v6"] = {"version": v6_status.get("version")}
        print("[{0}] upgrade_v6 version={1}".format(stamp(), v6_status.get("version")))
        if v6_status.get("version") not in (6, 7):
            raise SystemExit("expected schema version 6+ after upgrade_v6, got {0}".format(v6_status))

        if v6_status.get("version") < 7:
            upgrade_v7(store, owned_nonproduction=True)
        validate_v7(store)
        v7_status = status(store.db)
        evidence["steps"]["upgrade_v7_first"] = {"version": v7_status.get("version")}
        print("[{0}] upgrade_v7 version={1}".format(stamp(), v7_status.get("version")))
        if v7_status.get("version") != 7:
            raise SystemExit("expected schema version 7 after upgrade_v7, got {0}".format(v7_status))

        upgrade_v7(store, owned_nonproduction=True)
        validate_v7(store)
        v7_again = status(store.db)
        evidence["steps"]["upgrade_v7_idempotent"] = {"version": v7_again.get("version")}
        print("[{0}] upgrade_v7 rerun version={1} (idempotent)".format(stamp(), v7_again.get("version")))
        if v7_again.get("version") != 7:
            raise SystemExit("expected schema version 7 after idempotent upgrade_v7")
    finally:
        try:
            store.close()
        except Exception:
            pass

    rows = meta_rows(psycopg, admin_dsn)
    migs = migrations_rows(psycopg, admin_dsn)
    meta = {key: value for _tenant, key, value in rows if _tenant == "schema"}
    evidence["ks_v7_meta_columns"] = ["tenant_id", "key", "value"]
    evidence["ks_v7_meta"] = [{"tenant_id": a, "key": b, "value": c} for a, b, c in rows]
    evidence["schema_migrations"] = [{"version": a, "name": b} for a, b in migs]
    if meta.get("schema_version") != "7":
        raise SystemExit("ks_v7_meta schema_version is not 7")
    if meta.get("schema_v7_prod_migration_authorized") != "false":
        raise SystemExit("ks_v7_meta schema_v7_prod_migration_authorized is not false")
    evidence["result"] = "PASS"
    print("[{0}] ks_v7_meta is key/value rows; schema_version=7; schema_v7_prod_migration_authorized=false".format(stamp()))
    print("[{0}] schema_migrations={1}".format(stamp(), ",".join("{0}:{1}".format(a, b) for a, b in migs)))

    if args.evidence:
        ev = Path(args.evidence)
        ev.parent.mkdir(parents=True, exist_ok=True)
        ev.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("[{0}] wrote evidence (no secrets) to a gitignored path".format(stamp()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
