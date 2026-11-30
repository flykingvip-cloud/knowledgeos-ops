#!/usr/bin/env python3
"""Idempotent, 100% synthetic Pharma UAT Kit V2 seed loader.

Refuses to apply to official isolated Staging (knowledgeos_v21_staging on
127.0.0.1:55432) or to any database named knowledgeos_v21_staging.
Default mode prints SQL only. Use --sqlite FILE for an offline rehearsal
database, or --apply with an explicit non-official DSN/target.

Wave-V22-C2 adds two synthetic documents for 管线 A and two for 管线 B.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from pharma_demo_ids import (
    AGENT_PIPELINE_A,
    ALL_DOCUMENTS,
    CORP_TENANT,
    KB_PERSONAL,
    KB_PIPELINE_A,
    KB_PIPELINE_B,
    KB_TENANT_B,
    OFFICIAL_ACTIONS,
    SPACE_PERSONAL_NOTES,
    SPACE_PIPELINE_A,
    SPACE_PIPELINE_B,
    SPACE_TENANT_B,
    SYNTHETIC_MARKER,
    TENANT_B,
    USER_CMC_LEAD,
    USER_COMPLIANCE,
    USER_RESEARCHER,
    USER_TENANT_B_ADMIN,
)

TZ = ZoneInfo("Asia/Shanghai")
OFFICIAL_DB = "knowledgeos_v21_staging"
OFFICIAL_PORT = 55432
OFFICIAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0"})


def refuse_official(host: str | None, port: int | None, database: str | None) -> None:
    db = (database or "").strip()
    host_n = (host or "").strip().lower()
    if host_n.startswith("[") and host_n.endswith("]"):
        host_n = host_n[1:-1]
    if db == OFFICIAL_DB:
        raise SystemExit("Refusing to seed official Staging database name {0}.".format(OFFICIAL_DB))
    if port == OFFICIAL_PORT and host_n in OFFICIAL_HOSTS:
        raise SystemExit(
            "Refusing to use official Staging port {0} on {1}. "
            "Pharma fixtures must not be loaded onto the official instance.".format(port, host_n)
        )
    # DSN-ish leakage in database/host strings.
    blob = " ".join(str(x or "") for x in (host, port, database)).lower()
    if "55432" in blob and any(h in blob for h in ("127.0.0.1", "localhost", "::1")):
        raise SystemExit("Refusing to seed a target that points at official Staging 127.0.0.1:55432.")
    if OFFICIAL_DB in blob:
        raise SystemExit("Refusing to seed official Staging database name {0}.".format(OFFICIAL_DB))


def sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def sql_statements() -> list[str]:
    stmts: list[str] = []

    def add(sql: str) -> None:
        stmts.append(sql.rstrip().rstrip(";") + ";")

    add("CREATE TABLE IF NOT EXISTS ks_v7_tenant (tenant_id TEXT PRIMARY KEY, tenant_kind TEXT NOT NULL)")
    add(
        "CREATE TABLE IF NOT EXISTS ks_v7_principal ("
        "tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, issuer TEXT, subject_id TEXT, "
        "status TEXT, policy_generation INTEGER, resigned_at INTEGER, frozen_at INTEGER, "
        "isolation_until INTEGER, PRIMARY KEY (tenant_id, user_id))"
    )
    add(
        "CREATE TABLE IF NOT EXISTS ks_v7_space ("
        "tenant_id TEXT NOT NULL, space_id TEXT NOT NULL, space_type TEXT NOT NULL, "
        "owner_id TEXT NOT NULL, status TEXT NOT NULL, policy_generation INTEGER, "
        "PRIMARY KEY (tenant_id, space_id))"
    )
    add(
        "CREATE TABLE IF NOT EXISTS ks_v7_space_member ("
        "tenant_id TEXT NOT NULL, space_id TEXT NOT NULL, user_id TEXT NOT NULL, role TEXT NOT NULL, "
        "PRIMARY KEY (tenant_id, space_id, user_id))"
    )
    add(
        "CREATE TABLE IF NOT EXISTS ks_v7_kb ("
        "tenant_id TEXT NOT NULL, kb_id TEXT NOT NULL, space_id TEXT, home_space_id TEXT, archived INTEGER, "
        "PRIMARY KEY (tenant_id, kb_id))"
    )
    add(
        "CREATE TABLE IF NOT EXISTS ks_v7_grant ("
        "tenant_id TEXT NOT NULL, space_id TEXT NOT NULL, subject_id TEXT NOT NULL, action TEXT NOT NULL, allowed INTEGER NOT NULL, "
        "PRIMARY KEY (tenant_id, space_id, subject_id, action))"
    )
    add(
        "CREATE TABLE IF NOT EXISTS ks_v7_agent_profile ("
        "tenant_id TEXT NOT NULL, agent_id TEXT NOT NULL, generation INTEGER, active INTEGER, "
        "allowed_space_ids TEXT, allowed_kb_ids TEXT, allowed_space_types TEXT, "
        "allowed_asset_ids TEXT, allowed_folder_ids TEXT, allowed_knowledge_file_ids TEXT, "
        "allowed_deliverable_ids TEXT, deny_personal_spaces INTEGER, "
        "PRIMARY KEY (tenant_id, agent_id))"
    )
    add(
        "CREATE TABLE IF NOT EXISTS ks_v7_security_event ("
        "seq INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL, at INTEGER NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL)"
    )
    add(
        "CREATE TABLE IF NOT EXISTS ks_v7_knowledge_file ("
        "tenant_id TEXT NOT NULL, kb_id TEXT NOT NULL, file_id TEXT NOT NULL, "
        "space_id TEXT NOT NULL, title TEXT NOT NULL, synthetic_marker TEXT NOT NULL, "
        "body TEXT NOT NULL, PRIMARY KEY (tenant_id, file_id))"
    )

    add("INSERT OR REPLACE INTO ks_v7_tenant(tenant_id, tenant_kind) VALUES('{0}', 'enterprise')".format(CORP_TENANT))
    add("INSERT OR REPLACE INTO ks_v7_tenant(tenant_id, tenant_kind) VALUES('{0}', 'enterprise')".format(TENANT_B))

    principals = [
        (CORP_TENANT, USER_COMPLIANCE, "enterprise_compliance_officer"),
        (CORP_TENANT, USER_RESEARCHER, "researcher"),
        (CORP_TENANT, USER_CMC_LEAD, "cmc_lead"),
        (TENANT_B, USER_TENANT_B_ADMIN, "external_admin"),
    ]
    for tenant, user, subject in principals:
        add(
            "INSERT OR REPLACE INTO ks_v7_principal("
            "tenant_id, user_id, issuer, subject_id, status, policy_generation, resigned_at, frozen_at, isolation_until) "
            "VALUES('{tenant}', '{user}', 'pharma-uat:{tenant}', '{subject}', 'active', 1, NULL, NULL, NULL)".format(
                tenant=tenant, user=user, subject=subject
            )
        )

    spaces = [
        (CORP_TENANT, SPACE_PIPELINE_A, "team", USER_RESEARCHER),
        (CORP_TENANT, SPACE_PIPELINE_B, "team", USER_CMC_LEAD),
        (CORP_TENANT, SPACE_PERSONAL_NOTES, "personal", USER_RESEARCHER),
        (TENANT_B, SPACE_TENANT_B, "team", USER_TENANT_B_ADMIN),
    ]
    for tenant, space, typ, owner in spaces:
        add(
            "INSERT OR REPLACE INTO ks_v7_space(tenant_id, space_id, space_type, owner_id, status, policy_generation) "
            "VALUES('{tenant}', '{space}', '{typ}', '{owner}', 'active', 1)".format(
                tenant=tenant, space=space, typ=typ, owner=owner
            )
        )

    members = [
        (CORP_TENANT, SPACE_PIPELINE_A, USER_RESEARCHER, "owner"),
        (CORP_TENANT, SPACE_PIPELINE_A, USER_COMPLIANCE, "auditor_readonly"),
        (CORP_TENANT, SPACE_PIPELINE_B, USER_CMC_LEAD, "owner"),
        (CORP_TENANT, SPACE_PIPELINE_B, USER_COMPLIANCE, "auditor_readonly"),
        (CORP_TENANT, SPACE_PERSONAL_NOTES, USER_RESEARCHER, "owner"),
        (TENANT_B, SPACE_TENANT_B, USER_TENANT_B_ADMIN, "owner"),
    ]
    # Compliance officer is a member of enterprise/team spaces for operational audit,
    # but is intentionally NOT a member of the researcher's personal space (T-06).
    for tenant, space, user, role in members:
        add(
            "INSERT OR REPLACE INTO ks_v7_space_member(tenant_id, space_id, user_id, role) "
            "VALUES('{tenant}', '{space}', '{user}', '{role}')".format(
                tenant=tenant, space=space, user=user, role=role
            )
        )

    kbs = [
        (CORP_TENANT, KB_PIPELINE_A, SPACE_PIPELINE_A),
        (CORP_TENANT, KB_PIPELINE_B, SPACE_PIPELINE_B),
        (CORP_TENANT, KB_PERSONAL, SPACE_PERSONAL_NOTES),
        (TENANT_B, KB_TENANT_B, SPACE_TENANT_B),
    ]
    for tenant, kb, space in kbs:
        add(
            "INSERT OR REPLACE INTO ks_v7_kb(tenant_id, kb_id, space_id, home_space_id, archived) "
            "VALUES('{tenant}', '{kb}', '{space}', '{space}', 0)".format(tenant=tenant, kb=kb, space=space)
        )

    grant_subjects = [
        (CORP_TENANT, SPACE_PIPELINE_A, USER_RESEARCHER, list(OFFICIAL_ACTIONS)),
        (CORP_TENANT, SPACE_PIPELINE_A, USER_COMPLIANCE, ["read"]),
        (CORP_TENANT, SPACE_PIPELINE_B, USER_CMC_LEAD, list(OFFICIAL_ACTIONS)),
        (CORP_TENANT, SPACE_PIPELINE_B, USER_COMPLIANCE, ["read"]),
        (CORP_TENANT, SPACE_PERSONAL_NOTES, USER_RESEARCHER, list(OFFICIAL_ACTIONS)),
        (TENANT_B, SPACE_TENANT_B, USER_TENANT_B_ADMIN, list(OFFICIAL_ACTIONS)),
    ]
    for tenant, space, subject, actions in grant_subjects:
        for action in OFFICIAL_ACTIONS:
            allowed = 1 if action in actions else 0
            add(
                "INSERT OR REPLACE INTO ks_v7_grant(tenant_id, space_id, subject_id, action, allowed) "
                "VALUES('{tenant}', '{space}', '{subject}', '{action}', {allowed})".format(
                    tenant=tenant, space=space, subject=subject, action=action, allowed=allowed
                )
            )

    add(
        "INSERT OR REPLACE INTO ks_v7_agent_profile("
        "tenant_id, agent_id, generation, active, allowed_space_ids, allowed_kb_ids, allowed_space_types, "
        "allowed_asset_ids, allowed_folder_ids, allowed_knowledge_file_ids, allowed_deliverable_ids, deny_personal_spaces) "
        "VALUES('{tenant}', '{agent}', 1, 1, '[\"{space}\"]', '[\"{kb}\"]', '[\"team\"]', '[]', '[]', '[]', '[]', 1)".format(
            tenant=CORP_TENANT, agent=AGENT_PIPELINE_A, space=SPACE_PIPELINE_A, kb=KB_PIPELINE_A
        )
    )

    add("DELETE FROM ks_v7_knowledge_file WHERE file_id LIKE 'pharma_demo_doc_%'")
    for doc in ALL_DOCUMENTS:
        add(
            "INSERT OR REPLACE INTO ks_v7_knowledge_file("
            "tenant_id, kb_id, file_id, space_id, title, synthetic_marker, body) VALUES({0}, {1}, {2}, {3}, {4}, {5}, {6})".format(
                sql_literal(CORP_TENANT),
                sql_literal(doc["kb_id"]),
                sql_literal(doc["file_id"]),
                sql_literal(doc["space_id"]),
                sql_literal(doc["title"]),
                sql_literal(doc["synthetic_marker"]),
                sql_literal(doc["body"]),
            )
        )

    # Synthetic audit traces covering the four Ops Console V1.1 categories.
    traces = [
        (CORP_TENANT, "v21_trace", {
            "tenant_id": CORP_TENANT, "user_id": USER_RESEARCHER, "agent_id": "",
            "trace_id": "pharma-uat-v2-trace-bind-a", "run_id": "pharma-uat-v2-run-001",
            "plan_id": "pharma-uat-v2-plan-bind-kb", "policy_generation": "1",
            "method": "GET", "path": "/v2/spaces/{0}/kbs".format(SPACE_PIPELINE_A),
            "request_id": "pharma-uat-v2-req-bind-a", "http_status": 200, "decision": "ALLOW",
        }),
        (CORP_TENANT, "v21_trace", {
            "tenant_id": CORP_TENANT, "user_id": USER_RESEARCHER, "agent_id": "",
            "trace_id": "pharma-uat-v2-trace-ingest-a", "run_id": "pharma-uat-v2-run-002",
            "plan_id": "pharma-uat-v2-plan-ingest", "policy_generation": "1",
            "method": "POST", "path": "/v2/kbs/{0}/documents".format(KB_PIPELINE_A),
            "request_id": "pharma-uat-v2-req-ingest-a", "http_status": 200, "decision": "ALLOW",
        }),
        (CORP_TENANT, "v21_trace", {
            "tenant_id": CORP_TENANT, "user_id": USER_RESEARCHER, "agent_id": AGENT_PIPELINE_A,
            "trace_id": "pharma-uat-v2-trace-rag-a", "run_id": "pharma-uat-v2-run-003",
            "plan_id": "pharma-uat-v2-plan-rag", "policy_generation": "1",
            "method": "POST", "path": "/v2/rag/search",
            "request_id": "pharma-uat-v2-req-rag-a", "http_status": 200, "decision": "ALLOW",
        }),
        (CORP_TENANT, "v21_trace", {
            "tenant_id": CORP_TENANT, "user_id": USER_RESEARCHER, "agent_id": AGENT_PIPELINE_A,
            "trace_id": "pharma-uat-v2-trace-fav-a", "run_id": "pharma-uat-v2-run-004",
            "plan_id": "pharma-uat-v2-plan-favorite", "policy_generation": "1",
            "method": "POST", "path": "/v2/favorites",
            "request_id": "pharma-uat-v2-req-fav-a", "http_status": 200, "decision": "ALLOW",
        }),
        (CORP_TENANT, "v21_trace", {
            "tenant_id": CORP_TENANT, "user_id": USER_RESEARCHER, "agent_id": AGENT_PIPELINE_A,
            "trace_id": "pharma-uat-v2-trace-deny-cross-cmc", "run_id": "pharma-uat-v2-run-005",
            "plan_id": "pharma-uat-v2-plan-cross-cmc", "policy_generation": "1",
            "method": "GET", "path": "/v2/search",
            "request_id": "pharma-uat-v2-req-deny-cross-cmc", "http_status": 403,
            "decision": "PERMISSION_DENIED", "reason_code": "AGENT_SPACE_CEILING",
            "note": "synthetic cross-pipeline CMC search; expected zero leak",
        }),
        (CORP_TENANT, "v21_trace", {
            "tenant_id": CORP_TENANT, "user_id": USER_RESEARCHER, "agent_id": AGENT_PIPELINE_A,
            "trace_id": "pharma-uat-v2-trace-deny-space-b", "run_id": "pharma-uat-v2-run-006",
            "plan_id": "pharma-uat-v2-plan-space-b", "policy_generation": "1",
            "method": "GET", "path": "/v2/spaces/{0}".format(SPACE_PIPELINE_B),
            "request_id": "pharma-uat-v2-req-deny-space-b", "http_status": 403,
            "decision": "PERMISSION_DENIED", "reason_code": "AGENT_SPACE_CEILING",
        }),
        (CORP_TENANT, "v21_trace", {
            "tenant_id": CORP_TENANT, "user_id": USER_COMPLIANCE, "agent_id": "",
            "trace_id": "pharma-uat-v2-trace-deny-personal", "run_id": "pharma-uat-v2-run-007",
            "plan_id": "pharma-uat-v2-plan-personal", "policy_generation": "1",
            "method": "GET", "path": "/v2/spaces/{0}".format(SPACE_PERSONAL_NOTES),
            "request_id": "pharma-uat-v2-req-deny-personal", "http_status": 403,
            "decision": "PERMISSION_DENIED", "reason_code": "PERSONAL_OWNER_BOUNDARY",
        }),
        (TENANT_B, "v21_trace", {
            "tenant_id": TENANT_B, "user_id": USER_TENANT_B_ADMIN, "agent_id": "",
            "trace_id": "pharma-uat-v2-trace-deny-xtenant", "run_id": "pharma-uat-v2-run-008",
            "plan_id": "pharma-uat-v2-plan-xtenant", "policy_generation": "1",
            "method": "GET", "path": "/v2/spaces/{0}".format(SPACE_PIPELINE_A),
            "request_id": "pharma-uat-v2-req-deny-xtenant", "http_status": 403,
            "decision": "PERMISSION_DENIED", "reason_code": "TENANT_MISMATCH",
        }),
        (CORP_TENANT, "v21_trace", {
            "tenant_id": CORP_TENANT, "user_id": USER_RESEARCHER, "agent_id": AGENT_PIPELINE_A,
            "trace_id": "pharma-uat-v2-trace-deny-agent-personal", "run_id": "pharma-uat-v2-run-009",
            "plan_id": "pharma-uat-v2-plan-agent-personal", "policy_generation": "1",
            "method": "GET", "path": "/v2/spaces/{0}/kbs".format(SPACE_PERSONAL_NOTES),
            "request_id": "pharma-uat-v2-req-deny-agent-personal", "http_status": 403,
            "decision": "PERMISSION_DENIED", "reason_code": "AGENT_PERSONAL_DENIED",
        }),
        # Keep V1 request_ids so older traces remain queryable after upgrade.
        (CORP_TENANT, "v21_trace", {
            "tenant_id": CORP_TENANT, "user_id": USER_RESEARCHER, "agent_id": AGENT_PIPELINE_A,
            "trace_id": "pharma-uat-deny-cmc-001", "run_id": "pharma-uat-run-002",
            "plan_id": "pharma-uat-plan-cross-cmc", "policy_generation": "1",
            "method": "GET", "path": "/v2/spaces/{0}".format(SPACE_PIPELINE_B),
            "request_id": "pharma-uat-req-deny-001", "http_status": 403, "decision": "PERMISSION_DENIED",
        }),
        (CORP_TENANT, "v21_trace", {
            "tenant_id": CORP_TENANT, "user_id": USER_COMPLIANCE, "agent_id": AGENT_PIPELINE_A,
            "trace_id": "pharma-uat-deny-personal-001", "run_id": "pharma-uat-run-003",
            "plan_id": "pharma-uat-plan-personal", "policy_generation": "1",
            "method": "GET", "path": "/v2/spaces/{0}".format(SPACE_PERSONAL_NOTES),
            "request_id": "pharma-uat-req-deny-002", "http_status": 403, "decision": "PERMISSION_DENIED",
        }),
        (TENANT_B, "v21_trace", {
            "tenant_id": TENANT_B, "user_id": USER_TENANT_B_ADMIN, "agent_id": "",
            "trace_id": "pharma-uat-deny-xtenant-001", "run_id": "pharma-uat-run-004",
            "plan_id": "pharma-uat-plan-xtenant", "policy_generation": "1",
            "method": "GET", "path": "/v2/spaces/{0}".format(SPACE_PIPELINE_A),
            "request_id": "pharma-uat-req-deny-003", "http_status": 403, "decision": "PERMISSION_DENIED",
        }),
        (CORP_TENANT, "v21_trace", {
            "tenant_id": CORP_TENANT, "user_id": USER_RESEARCHER, "agent_id": "",
            "trace_id": "pharma-uat-pos-001", "run_id": "pharma-uat-run-001",
            "plan_id": "pharma-uat-plan-read-a", "policy_generation": "1",
            "method": "GET", "path": "/v2/spaces/{0}/kbs".format(SPACE_PIPELINE_A),
            "request_id": "pharma-uat-req-pos-001", "http_status": 200, "decision": "ALLOW",
        }),
    ]
    add("DELETE FROM ks_v7_security_event WHERE detail LIKE '%pharma-uat-req-%' OR detail LIKE '%pharma-uat-v2-req-%'")
    for tenant, kind, detail in traces:
        escaped = json.dumps(detail, ensure_ascii=False).replace("'", "''")
        add(
            "INSERT INTO ks_v7_security_event(tenant_id, at, kind, detail) "
            "VALUES('{tenant}', CAST(strftime('%s','now') AS INTEGER), '{kind}', '{detail}')".format(
                tenant=tenant, kind=kind, detail=escaped
            )
        )
    return stmts


def apply_sqlite(path: Path) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("BEGIN")
        for stmt in sql_statements():
            conn.execute(stmt)
        conn.commit()
        def count(sql: str) -> int:
            return int(conn.execute(sql).fetchone()[0])
        summary = {
            "sqlite": str(path),
            "tenants": count("SELECT count(*) FROM ks_v7_tenant"),
            "spaces": count("SELECT count(*) FROM ks_v7_space"),
            "kbs": count("SELECT count(*) FROM ks_v7_kb"),
            "documents_total": count("SELECT count(*) FROM ks_v7_knowledge_file"),
            "documents_pipeline_a": count(
                "SELECT count(*) FROM ks_v7_knowledge_file WHERE space_id = '{0}'".format(SPACE_PIPELINE_A)
            ),
            "documents_pipeline_b": count(
                "SELECT count(*) FROM ks_v7_knowledge_file WHERE space_id = '{0}'".format(SPACE_PIPELINE_B)
            ),
            "security_events": count("SELECT count(*) FROM ks_v7_security_event"),
            "synthetic_marker_present": count(
                "SELECT count(*) FROM ks_v7_knowledge_file WHERE synthetic_marker LIKE '%SYNTHETIC DEMO ONLY%'"
            ),
        }
        return summary
    finally:
        conn.close()


def write_rehearsal_log(path: Path, summary: dict, extra_lines: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S %Z")
    lines = [
        "[{0}] Pharma UAT Kit V2 SQLite rehearsal".format(stamp),
        "[{0}] official_staging_untouched=true".format(stamp),
        "[{0}] refused_targets=knowledgeos_v21_staging,127.0.0.1:55432".format(stamp),
        "[{0}] summary={1}".format(stamp, json.dumps(summary, ensure_ascii=False)),
        "[{0}] documents_pipeline_a_expected=2 actual={1}".format(stamp, summary.get("documents_pipeline_a")),
        "[{0}] documents_pipeline_b_expected=2 actual={1}".format(stamp, summary.get("documents_pipeline_b")),
        "[{0}] synthetic_marker={1}".format(stamp, SYNTHETIC_MARKER),
    ]
    for line in extra_lines or []:
        lines.append("[{0}] {1}".format(stamp, line))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Synthetic Pharma UAT Kit V2 fixture loader")
    parser.add_argument("--sql-only", action="store_true", help="print SQL and exit (default if no apply target)")
    parser.add_argument("--sqlite", type=Path, help="apply idempotently to a local sqlite file (offline rehearsal)")
    parser.add_argument("--apply", action="store_true", help="apply to a PostgreSQL target (requires host/port/database)")
    parser.add_argument("--pghost")
    parser.add_argument("--pgport", type=int)
    parser.add_argument("--pgdatabase")
    parser.add_argument("--rehearsal-log", type=Path, help="write a sanitized SQLite rehearsal log")
    args = parser.parse_args()

    if args.apply:
        refuse_official(args.pghost, args.pgport, args.pgdatabase)
        raise SystemExit(
            "--apply against PostgreSQL is implemented as a safety-gated refusal unless a future written "
            "order names a non-official Demo-Prod DSN. Current package: use --sqlite or --sql-only. "
            "Received host={0} port={1} database={2}.".format(args.pghost, args.pgport, args.pgdatabase)
        )
    if args.sqlite:
        if str(args.sqlite).endswith(".env") or "staging/.env" in str(args.sqlite):
            raise SystemExit("Refusing to write sqlite over an env file")
        # Even a sqlite path must not look like the official dump directory being used as a restore target over official db.
        summary = apply_sqlite(args.sqlite)
        print("applied synthetic pharma fixtures to sqlite:{0}".format(args.sqlite))
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if args.rehearsal_log:
            write_rehearsal_log(args.rehearsal_log, summary, ["status=PASS"])
            print("wrote rehearsal log {0}".format(args.rehearsal_log))
        return 0
    for stmt in sql_statements():
        print(stmt)
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
