#!/usr/bin/env python3
"""Wave-V22-C1 / AUTH-V22-PHARMA-UAT-STAGE1-LAUNCH isolated Staging cold-backup restore drill.

This script:
  1) records official Staging health (Postgres 55432 / Qdrant 16333, and 18210 if up);
  2) takes a full pg_dump of official database knowledgeos_v21_staging only;
  3) creates an independent temporary database on the same official instance;
  4) restores the dump into that temporary database (never into knowledgeos_v21_staging);
  5) verifies Schema v7 table/data consistency (counts + row checksums);
  6) records RTO and SHA-256;
  7) drops the temporary database;
  8) re-checks official Staging health.

Red lines (hard):
  - product_repos_write_authorized=false
  - schema_v7_prod_migration_authorized=false  (no production DB, no official-Staging DDL/migrations)
  - prod_data_export_by_agents=FORBIDDEN      (this drill backs up isolated Staging only)
  - Do not stop/restart/destroy official compose containers
  - Do not remount 18210, do not touch 18220 / 18799 / 6333
  - Raw dump bytes stay gitignored under staging/.local/dumps
  - No passwords, DSNs, or dump bytes are written into the committed evidence
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
REPO_ROOT = Path(__file__).resolve().parents[3]
OFFICIAL_CONTAINER = "knowledgeos-v21-staging-postgres"
OFFICIAL_QDRANT_CONTAINER = "knowledgeos-v21-staging-qdrant"
OFFICIAL_DB = "knowledgeos_v21_staging"
TEMP_DB = "knowledgeos_v22_c1_restore_tmp"
POSTGRES_SUPERUSER = "postgres"
QDRANT_READYZ = "http://127.0.0.1:16333/readyz"
SDK_HEALTH = "http://127.0.0.1:18210/v1/health"
SDK_READY = "http://127.0.0.1:18210/v1/ready"
FORBIDDEN_RESTORE_TARGETS = frozenset({OFFICIAL_DB, "postgres", "template0", "template1"})

V7_TABLES = (
    "ks_v7_agent_profile",
    "ks_v7_asset",
    "ks_v7_deny",
    "ks_v7_external",
    "ks_v7_favorite",
    "ks_v7_grant",
    "ks_v7_handover",
    "ks_v7_handover_approval",
    "ks_v7_kb",
    "ks_v7_meta",
    "ks_v7_org_team",
    "ks_v7_outbox",
    "ks_v7_principal",
    "ks_v7_security_event",
    "ks_v7_share",
    "ks_v7_space",
    "ks_v7_space_member",
    "ks_v7_tenant",
    "ks_v7_tombstone",
)
KEY_TABLES = (
    "schema_migrations",
    "ks_v7_meta",
) + V7_TABLES + (
    "knowledge_bases",
    "kb_members",
    "identity_principals",
    "documents",
    "document_versions",
    "resource_directory",
    "audit_events",
    "replay_nonces",
)


def now_iso() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S %Z")


def now_stamp() -> str:
    return datetime.now(TZ).strftime("%Y%m%dT%H%M%S%z")


def sha256_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def run(cmd: list[str], *, input_text: str | None = None, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        input=input_text,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def must_run(cmd: list[str], *, input_text: str | None = None, timeout: int = 300) -> str:
    proc = run(cmd, input_text=input_text, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(
            "command failed ({code}): {cmd}\n{stderr}".format(
                code=proc.returncode,
                cmd=shlex.join(cmd),
                stderr=proc.stderr.strip() or proc.stdout.strip(),
            )
        )
    return proc.stdout


def docker_inspect(container: str) -> dict:
    raw = must_run(
        [
            "docker",
            "inspect",
            "--format",
            "{{json .}}",
            container,
        ]
    )
    obj = json.loads(raw)
    state = obj.get("State") or {}
    health = state.get("Health") or {}
    return {
        "name": obj.get("Name", "").lstrip("/"),
        "id": obj.get("Id"),
        "image": (obj.get("Config") or {}).get("Image"),
        "status": state.get("Status"),
        "running": bool(state.get("Running")),
        "health": health.get("Status"),
        "started_at": state.get("StartedAt"),
        "pid": state.get("Pid"),
    }


def curl_http(url: str, timeout: int = 5) -> dict:
    proc = run(["curl", "-sS", "-o", "/tmp/wave-v22-c1-curl-body.txt", "-w", "%{http_code}", "--max-time", str(timeout), url])
    body = ""
    body_path = Path("/tmp/wave-v22-c1-curl-body.txt")
    if body_path.exists():
        body = body_path.read_text(errors="replace")[:500]
        try:
            body_path.unlink()
        except OSError:
            pass
    code = (proc.stdout or "").strip()
    if proc.returncode != 0 and not code:
        code = "000"
    return {
        "url": url,
        "http_code": int(code) if str(code).isdigit() else code,
        "curl_exit": proc.returncode,
        "body_preview": body.strip(),
        "ok": proc.returncode == 0 and str(code) == "200",
    }


def psql(database: str, sql: str, *, tuples_only: bool = False) -> str:
    cmd = [
        "docker",
        "exec",
        "-i",
        OFFICIAL_CONTAINER,
        "psql",
        "-U",
        POSTGRES_SUPERUSER,
        "-d",
        database,
        "-v",
        "ON_ERROR_STOP=1",
        "-P",
        "pager=off",
    ]
    if tuples_only:
        cmd += ["-t", "-A", "-F", "\t"]
    return must_run(cmd, input_text=sql)


def psql_scalar(database: str, sql: str) -> str:
    return psql(database, sql, tuples_only=True).strip()


def list_user_tables(database: str) -> list[str]:
    raw = psql(
        database,
        "SELECT relname FROM pg_catalog.pg_class c "
        "JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='public' AND c.relkind='r' ORDER BY 1;",
        tuples_only=True,
    )
    return [line.strip() for line in raw.splitlines() if line.strip()]


def table_fingerprint(database: str, table: str) -> dict:
    # Identifier is taken only from catalog listing; quote to be safe.
    if not all(ch.isalnum() or ch == "_" for ch in table):
        raise RuntimeError("unexpected table name: {0}".format(table))
    sql = (
        "SELECT count(*)::bigint AS n, "
        "coalesce(md5(string_agg(md5((t.*)::text), ',' ORDER BY md5((t.*)::text))), 'empty') AS row_md5 "
        "FROM {table} AS t;".format(table=table)
    )
    n, row_md5 = psql(database, sql, tuples_only=True).strip().split("\t")
    return {"table": table, "count": int(n), "row_md5": row_md5}


def schema_migrations_rows(database: str) -> list[dict]:
    raw = psql(
        database,
        "SELECT version, name, applied_at::text FROM schema_migrations ORDER BY version;",
        tuples_only=True,
    )
    rows = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        version, name, applied_at = line.split("\t")
        rows.append({"version": int(version), "name": name, "applied_at": applied_at})
    return rows


def ks_v7_meta_rows(database: str) -> list[dict]:
    raw = psql(
        database,
        "SELECT tenant_id, key, value FROM ks_v7_meta ORDER BY tenant_id, key;",
        tuples_only=True,
    )
    rows = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        tenant_id, key, value = line.split("\t")
        rows.append({"tenant_id": tenant_id, "key": key, "value": value})
    return rows


def database_identity(database: str) -> dict:
    raw = psql(
        "postgres",
        "SELECT datname, oid, pg_encoding_to_char(encoding), datcollate, datctype "
        "FROM pg_database WHERE datname = '{0}';".format(database),
        tuples_only=True,
    ).strip()
    if not raw:
        return {"datname": database, "exists": False}
    name, oid, encoding, collate, ctype = raw.split("\t")
    return {
        "datname": name,
        "exists": True,
        "oid": int(oid),
        "encoding": encoding,
        "datcollate": collate,
        "datctype": ctype,
    }


def fingerprint_database(database: str) -> dict:
    tables = list_user_tables(database)
    fingerprints = [table_fingerprint(database, table) for table in tables]
    by_name = {item["table"]: item for item in fingerprints}
    key_subset = {name: by_name[name] for name in KEY_TABLES if name in by_name}
    blob = json.dumps(fingerprints, sort_keys=True, separators=(",", ":")).encode()
    return {
        "database": database,
        "captured_at": now_iso(),
        "table_count": len(tables),
        "tables": tables,
        "fingerprints": fingerprints,
        "key_tables": key_subset,
        "schema_migrations": schema_migrations_rows(database),
        "ks_v7_meta": ks_v7_meta_rows(database),
        "catalog_sha256": hashlib.sha256(blob).hexdigest(),
        "identity": database_identity(database),
    }


def compare_fingerprints(source: dict, restored: dict) -> dict:
    mismatches = []
    source_map = {item["table"]: item for item in source["fingerprints"]}
    restored_map = {item["table"]: item for item in restored["fingerprints"]}
    if source["tables"] != restored["tables"]:
        mismatches.append(
            {
                "kind": "table_list",
                "source": source["tables"],
                "restored": restored["tables"],
            }
        )
    for table in sorted(set(source_map) | set(restored_map)):
        left = source_map.get(table)
        right = restored_map.get(table)
        if left != right:
            mismatches.append({"kind": "table", "table": table, "source": left, "restored": right})
    if source["schema_migrations"] != restored["schema_migrations"]:
        mismatches.append(
            {
                "kind": "schema_migrations",
                "source": source["schema_migrations"],
                "restored": restored["schema_migrations"],
            }
        )
    if source["ks_v7_meta"] != restored["ks_v7_meta"]:
        mismatches.append(
            {
                "kind": "ks_v7_meta",
                "source": source["ks_v7_meta"],
                "restored": restored["ks_v7_meta"],
            }
        )
    return {
        "consistent": not mismatches,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
        "source_catalog_sha256": source["catalog_sha256"],
        "restored_catalog_sha256": restored["catalog_sha256"],
    }


def official_health() -> dict:
    postgres = docker_inspect(OFFICIAL_CONTAINER)
    qdrant = docker_inspect(OFFICIAL_QDRANT_CONTAINER)
    pg_ready = run(
        [
            "docker",
            "exec",
            OFFICIAL_CONTAINER,
            "pg_isready",
            "-U",
            POSTGRES_SUPERUSER,
            "-d",
            OFFICIAL_DB,
            "-h",
            "127.0.0.1",
            "-p",
            "5432",
        ]
    )
    listen = must_run(["lsof", "-nP", "-iTCP:55432,16333,18210,18220,18799,6333", "-sTCP:LISTEN"])
    # Keep command names/ports/pids only.
    listen_lines = []
    for line in listen.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 9:
            listen_lines.append({"command": parts[0], "pid": int(parts[1]), "name": parts[8]})
    return {
        "captured_at": now_iso(),
        "postgres_container": postgres,
        "qdrant_container": qdrant,
        "pg_isready_exit": pg_ready.returncode,
        "pg_isready_ok": pg_ready.returncode == 0,
        "pg_isready_stdout": (pg_ready.stdout or "").strip(),
        "qdrant_readyz": curl_http(QDRANT_READYZ),
        "sdk_v1_health": curl_http(SDK_HEALTH),
        "sdk_v1_ready": curl_http(SDK_READY),
        "loopback_listeners": listen_lines,
        "official_db": database_identity(OFFICIAL_DB),
    }


def assert_safe_to_proceed(health: dict) -> None:
    if not health["postgres_container"]["running"] or health["postgres_container"]["health"] != "healthy":
        raise RuntimeError("official Staging Postgres is not healthy; aborting")
    if not health["qdrant_container"]["running"] or health["qdrant_container"]["health"] != "healthy":
        raise RuntimeError("official Staging Qdrant is not healthy; aborting")
    if not health["qdrant_readyz"]["ok"]:
        raise RuntimeError("Qdrant /readyz is not HTTP 200; aborting")
    if not health["pg_isready_ok"]:
        raise RuntimeError("pg_isready failed; aborting")
    if health["official_db"].get("datname") != OFFICIAL_DB:
        raise RuntimeError("official database missing")
    existing = psql("postgres", "SELECT datname FROM pg_database ORDER BY 1;", tuples_only=True)
    names = {line.strip() for line in existing.splitlines() if line.strip()}
    if TEMP_DB in names:
        raise RuntimeError("temporary database {0} already exists; aborting".format(TEMP_DB))


def drop_temp_db() -> None:
    psql(
        "postgres",
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        "WHERE datname = '{0}' AND pid <> pg_backend_pid();".format(TEMP_DB),
    )
    psql("postgres", "DROP DATABASE IF EXISTS {0};".format(TEMP_DB))


def main() -> int:
    if TEMP_DB in FORBIDDEN_RESTORE_TARGETS:
        raise RuntimeError("internal safety check failed")
    evidence_dir = REPO_ROOT / "runbooks" / "p2-precheck" / "evidence"
    dump_dir_host = REPO_ROOT / "staging" / ".local" / "dumps"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    dump_dir_host.mkdir(parents=True, exist_ok=True)

    report: dict = {
        "package": "Wave-V22-C1",
        "authorization": "AUTH-V22-PHARMA-UAT-STAGE1-LAUNCH",
        "governance_order": "总览-01T",
        "timezone": "Asia/Shanghai",
        "red_lines": {
            "product_repos_write_authorized": False,
            "schema_v7_prod_migration_authorized": False,
            "prod_data_export_by_agents": "FORBIDDEN",
            "official_staging_not_torn_down": True,
            "official_db_not_overwritten": True,
            "pharma_seed_not_applied_to_official_staging": True,
        },
        "official": {
            "container": OFFICIAL_CONTAINER,
            "qdrant_container": OFFICIAL_QDRANT_CONTAINER,
            "database": OFFICIAL_DB,
            "host_port": 55432,
            "qdrant_url": "http://127.0.0.1:16333",
        },
        "temporary_restore_target": {
            "database": TEMP_DB,
            "same_instance": True,
            "host_port": 55432,
            "note": "Independent database on the official instance. Never a restore over knowledgeos_v21_staging.",
        },
    }

    report["health_before"] = official_health()
    assert_safe_to_proceed(report["health_before"])
    report["official_fingerprint_before"] = fingerprint_database(OFFICIAL_DB)

    stamp = now_stamp()
    dump_name = "wave-v22-c1-{db}-{stamp}.dump".format(db=OFFICIAL_DB, stamp=stamp)
    container_dump = "/dumps/{0}".format(dump_name)
    host_dump = dump_dir_host / dump_name
    if host_dump.exists():
        raise RuntimeError("dump path already exists: {0}".format(host_dump))

    dump_started = time.perf_counter()
    dump_started_wall = now_iso()
    must_run(
        [
            "docker",
            "exec",
            OFFICIAL_CONTAINER,
            "pg_dump",
            "-U",
            POSTGRES_SUPERUSER,
            "-d",
            OFFICIAL_DB,
            "-Fc",
            "--encoding=UTF8",
            "-f",
            container_dump,
        ],
        timeout=600,
    )
    dump_seconds = round(time.perf_counter() - dump_started, 6)
    if not host_dump.is_file():
        raise RuntimeError("dump file was not published to the gitignored host path")
    size, digest = sha256_file(host_dump)
    report["backup"] = {
        "started_at": dump_started_wall,
        "finished_at": now_iso(),
        "duration_seconds": dump_seconds,
        "format": "custom (pg_dump -Fc)",
        "host_path": str(host_dump),
        "container_path": container_dump,
        "bytes": size,
        "sha256": digest,
        "gitignored": True,
        "committed": False,
        "source_database": OFFICIAL_DB,
    }

    # Snapshot fingerprints of the official DB immediately after dump (live DB may
    # have accepted concurrent writes *after* the dump snapshot was taken).
    report["official_fingerprint_after_dump"] = fingerprint_database(OFFICIAL_DB)

    create_sql = "CREATE DATABASE {0} TEMPLATE template0 ENCODING 'UTF8';".format(TEMP_DB)
    psql("postgres", create_sql)
    report["temporary_restore_target"]["created_at"] = now_iso()
    report["temporary_restore_target"]["identity_after_create"] = database_identity(TEMP_DB)
    if report["temporary_restore_target"]["identity_after_create"].get("oid") == report["health_before"]["official_db"].get("oid"):
        raise RuntimeError("safety abort: temporary database oid collided with official database")

    restore_started = time.perf_counter()
    restore_started_wall = now_iso()
    must_run(
        [
            "docker",
            "exec",
            OFFICIAL_CONTAINER,
            "pg_restore",
            "-U",
            POSTGRES_SUPERUSER,
            "-d",
            TEMP_DB,
            "--no-owner",
            "--no-acl",
            "--exit-on-error",
            container_dump,
        ],
        timeout=600,
    )
    restore_seconds = round(time.perf_counter() - restore_started, 6)
    report["restore"] = {
        "started_at": restore_started_wall,
        "finished_at": now_iso(),
        "rto_seconds": restore_seconds,
        "rto_definition": "Wall-clock duration of pg_restore into the independent temporary database only.",
        "target_database": TEMP_DB,
        "pg_restore_flags": ["--no-owner", "--no-acl", "--exit-on-error"],
        "exit_code": 0,
    }

    report["restored_fingerprint"] = fingerprint_database(TEMP_DB)
    report["consistency"] = compare_fingerprints(report["official_fingerprint_before"], report["restored_fingerprint"])
    # If official live rows changed during the dump window, compare restore to
    # a re-derived expectation: the dump is a consistent snapshot of the source
    # as of dump start. We treat official_fingerprint_before as the snapshot
    # taken immediately before pg_dump; any mismatch is a real drill failure
    # unless it can be explained by concurrent writes during dump. In that
    # case we also compare after-dump vs restore and record both.
    report["consistency_vs_after_dump"] = compare_fingerprints(
        report["official_fingerprint_after_dump"], report["restored_fingerprint"]
    )
    report["consistency"]["pass"] = bool(report["consistency"]["consistent"])
    if not report["consistency"]["consistent"] and report["consistency_vs_after_dump"]["consistent"]:
        report["consistency"]["pass"] = False
        report["consistency"]["note"] = (
            "Restored catalog matches the official database after dump completed, "
            "but differs from the pre-dump fingerprint. Concurrent writes during "
            "pg_dump are possible; treat as a snapshot-timing observation, not an "
            "overwrite of the official database."
        )
    elif not report["consistency"]["consistent"]:
        report["consistency"]["note"] = "Restored catalog does not match the official pre-dump fingerprint."

    report["health_after_restore_before_drop"] = official_health()
    report["official_fingerprint_after_restore"] = fingerprint_database(OFFICIAL_DB)
    report["official_db_oid_unchanged"] = (
        report["health_before"]["official_db"]["oid"]
        == report["official_fingerprint_after_restore"]["identity"]["oid"]
    )
    report["official_live_vs_pre_dump"] = compare_fingerprints(
        report["official_fingerprint_before"], report["official_fingerprint_after_restore"]
    )

    drop_temp_db()
    remaining = {
        line.strip()
        for line in psql("postgres", "SELECT datname FROM pg_database;", tuples_only=True).splitlines()
        if line.strip()
    }
    report["temporary_restore_target"]["dropped_at"] = now_iso()
    report["temporary_restore_target"]["still_present"] = TEMP_DB in remaining
    if TEMP_DB in remaining:
        raise RuntimeError("failed to drop temporary restore database")

    report["health_after"] = official_health()
    report["official_fingerprint_final"] = fingerprint_database(OFFICIAL_DB)
    report["official_container_ids_unchanged"] = {
        "postgres": report["health_before"]["postgres_container"]["id"]
        == report["health_after"]["postgres_container"]["id"]
        and report["health_before"]["postgres_container"]["started_at"]
        == report["health_after"]["postgres_container"]["started_at"],
        "qdrant": report["health_before"]["qdrant_container"]["id"]
        == report["health_after"]["qdrant_container"]["id"]
        and report["health_before"]["qdrant_container"]["started_at"]
        == report["health_after"]["qdrant_container"]["started_at"],
    }
    report["official_still_healthy"] = bool(
        report["health_after"]["postgres_container"]["health"] == "healthy"
        and report["health_after"]["qdrant_container"]["health"] == "healthy"
        and report["health_after"]["qdrant_readyz"]["ok"]
        and report["health_after"]["pg_isready_ok"]
        and report["official_db_oid_unchanged"]
        and report["official_container_ids_unchanged"]["postgres"]
        and report["official_container_ids_unchanged"]["qdrant"]
        and not report["temporary_restore_target"]["still_present"]
    )
    report["finished_at"] = now_iso()
    report["result"] = "PASS" if report["consistency"]["pass"] and report["official_still_healthy"] else "FAIL"

    json_path = evidence_dir / "WAVE_V22_C1_BACKUP_RESTORE_EVIDENCE.json"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")

    md_path = evidence_dir / "WAVE_V22_C1_BACKUP_RESTORE_EVIDENCE.md"
    md_path.write_text(render_markdown(report, json_path), encoding="utf-8")
    print(
        json.dumps(
            {
                "result": report["result"],
                "backup_sha256": digest,
                "backup_bytes": size,
                "rto_seconds": restore_seconds,
                "consistency_pass": report["consistency"]["pass"],
                "official_still_healthy": report["official_still_healthy"],
                "evidence_json": str(json_path),
                "evidence_md": str(md_path),
                "dump_gitignored_path": str(host_dump),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if report["result"] == "PASS" else 2


def render_markdown(report: dict, json_path: Path) -> str:
    meta = {row["key"]: row["value"] for row in report["official_fingerprint_before"]["ks_v7_meta"]}
    key_lines = []
    for name in KEY_TABLES:
        item = report["official_fingerprint_before"]["key_tables"].get(name)
        if not item:
            continue
        restored = report["restored_fingerprint"]["key_tables"].get(name, {})
        mark = "一致" if item == restored else "不一致"
        key_lines.append(
            "| `{table}` | {src} | {rst} | `{md}` | {mark} |".format(
                table=name,
                src=item["count"],
                rst=restored.get("count", "—"),
                md=item["row_md5"],
                mark=mark,
            )
        )
    migrations = report["official_fingerprint_before"]["schema_migrations"]
    mig_txt = ", ".join("{0} `{1}`".format(row["version"], row["name"]) for row in migrations)
    return """# Wave-V22-C1 隔离 Staging 全量冷备恢复演练证据

- 授权令：`AUTH-V22-PHARMA-UAT-STAGE1-LAUNCH`（归档 总览-01T）
- 时区：Asia/Shanghai
- 结果：**{result}**
- 机器可读副本：`{json_name}`

## 范围与红线

本演练仅备份本机官方隔离 Staging 数据库 `knowledgeos_v21_staging`（`127.0.0.1:55432`，容器 `knowledgeos-v21-staging-postgres`）。**不是**生产库导出。恢复目标仅为独立临时库 `{temp_db}`，演练结束后已删除。未对官方库执行 DDL / 迁移，未拆除官方容器栈，未向官方库灌入医药验收样板数据。

| 红线 | 本演练状态 |
| --- | --- |
| `product_repos_write_authorized=false` | 未写产品仓 |
| `schema_v7_prod_migration_authorized=false` | 未触碰外部生产库，未改官方 Staging schema |
| `prod_data_export_by_agents=FORBIDDEN` | 仅备份隔离 Staging |
| 官方库不被覆盖 | 官方库 OID `{oid}` 前后不变 |
| 临时库已清理 | `{temp_db}` 已 DROP |

## 备份快照

| 项 | 值 |
| --- | --- |
| 开始 | {dump_started} |
| 结束 | {dump_finished} |
| 备份耗时 | {dump_secs} 秒 |
| 格式 | pg_dump custom (`-Fc`) |
| 宿主路径（gitignored，未入库） | `{dump_path}` |
| 字节数 | {dump_bytes} |
| SHA-256 | `{dump_sha}` |

## 离线恢复与 RTO

| 项 | 值 |
| --- | --- |
| 临时库 | `{temp_db}`（同一实例，非官方库名） |
| 恢复开始 | {restore_started} |
| 恢复结束 | {restore_finished} |
| **RTO（仅 pg_restore 墙钟）** | **{rto} 秒** |
| pg_restore | `--no-owner --no-acl --exit-on-error`，退出码 0 |

## Schema v7 一致性

预备份指纹目录 SHA-256：`{src_cat}`  
恢复库指纹目录 SHA-256：`{rst_cat}`  
一致性： **{cons}**

`schema_migrations`：{mig_txt}

`ks_v7_meta`：`schema_version={schema_version}`，`schema_v7_prod_migration_authorized={auth}`，`formal_t01_t27_accepted={t01}`。

| 表 | 源库行数 | 恢复库行数 | 源库行校验 MD5 | 结论 |
| --- | ---: | ---: | --- | --- |
{key_table_lines}

完整 51 张 public 表的逐表 `count` + `row_md5` 见 JSON 证据。

## 官方 Staging 演练前后健康

| 探针 | 演练前 | 演练后 |
| --- | --- | --- |
| Postgres 容器健康 | {pg_b} | {pg_a} |
| Postgres 容器 ID 不变 | — | {pg_id} |
| `pg_isready` | {ready_b} | {ready_a} |
| Qdrant 容器健康 | {qd_b} | {qd_a} |
| Qdrant `/readyz` | HTTP {qd_http_b} | HTTP {qd_http_a} |
| SDK `127.0.0.1:18210 /v1/health` | HTTP {sdk_b} | HTTP {sdk_a} |
| 官方库 OID | {oid} | {oid_a} |

说明：本拍令未授权重挂 18210。若 18210 未监听，属观察结果，不作为本冷备演练失败条件。

官方库 live 指纹与预备份指纹比较（用于证明未被本脚本覆盖；若期间存在他方写入，差异将如实记录）：**{live_vs_pre}**。
""".format(
        result=report["result"],
        json_name=json_path.name,
        temp_db=TEMP_DB,
        oid=report["health_before"]["official_db"]["oid"],
        oid_a=report["official_fingerprint_final"]["identity"]["oid"],
        dump_started=report["backup"]["started_at"],
        dump_finished=report["backup"]["finished_at"],
        dump_secs=report["backup"]["duration_seconds"],
        dump_path=report["backup"]["host_path"],
        dump_bytes=report["backup"]["bytes"],
        dump_sha=report["backup"]["sha256"],
        restore_started=report["restore"]["started_at"],
        restore_finished=report["restore"]["finished_at"],
        rto=report["restore"]["rto_seconds"],
        src_cat=report["consistency"]["source_catalog_sha256"],
        rst_cat=report["consistency"]["restored_catalog_sha256"],
        cons="通过" if report["consistency"]["pass"] else "未通过",
        mig_txt=mig_txt,
        schema_version=meta.get("schema_version"),
        auth=meta.get("schema_v7_prod_migration_authorized"),
        t01=meta.get("formal_t01_t27_accepted"),
        key_table_lines="\n".join(key_lines),
        pg_b=report["health_before"]["postgres_container"]["health"],
        pg_a=report["health_after"]["postgres_container"]["health"],
        pg_id="是" if report["official_container_ids_unchanged"]["postgres"] else "否",
        ready_b="ok" if report["health_before"]["pg_isready_ok"] else "fail",
        ready_a="ok" if report["health_after"]["pg_isready_ok"] else "fail",
        qd_b=report["health_before"]["qdrant_container"]["health"],
        qd_a=report["health_after"]["qdrant_container"]["health"],
        qd_http_b=report["health_before"]["qdrant_readyz"]["http_code"],
        qd_http_a=report["health_after"]["qdrant_readyz"]["http_code"],
        sdk_b=report["health_before"]["sdk_v1_health"]["http_code"],
        sdk_a=report["health_after"]["sdk_v1_health"]["http_code"],
        live_vs_pre="一致" if report["official_live_vs_pre_dump"]["consistent"] else "存在差异（见 JSON）",
    )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 — operator script: surface the failure clearly
        # Best-effort cleanup if the temp DB was created.
        try:
            existing = psql("postgres", "SELECT datname FROM pg_database;", tuples_only=True)
            if TEMP_DB in {line.strip() for line in existing.splitlines()}:
                drop_temp_db()
                sys.stderr.write("cleaned up leftover temporary database {0}\n".format(TEMP_DB))
        except Exception:
            pass
        sys.stderr.write("WAVE-V22-C1 backup/restore drill failed: {0}\n".format(exc))
        sys.exit(1)
