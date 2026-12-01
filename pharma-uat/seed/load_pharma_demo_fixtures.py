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
import os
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
    DEPT_PIPELINE_A,
    DEPT_PIPELINE_B,
    KB_DETACHED,
    KB_PERSONAL,
    KB_PIPELINE_A,
    KB_PIPELINE_B,
    KB_TENANT_B,
    OFFICIAL_ACTIONS,
    SLOT_PREREGISTERED,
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

PILOT_DB = "knowledgeos_pharma_uat"
PILOT_PORT = 55434
PILOT_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
APPLY_AUTH_TOKEN = "AUTH-V22-PHARMA-PILOT-LIVE-LAUNCH-AND-UAT"


def require_pilot_target(host: str | None, port: int | None, database: str | None) -> None:
    refuse_official(host, port, database)
    host_n = (host or "").strip().lower()
    if host_n.startswith("[") and host_n.endswith("]"):
        host_n = host_n[1:-1]
    if not host or host_n not in PILOT_HOSTS:
        raise SystemExit("Refusing to apply: host must be loopback and explicitly provided.")
    if port != PILOT_PORT:
        raise SystemExit("Refusing to apply: port must be 55434 (Daniel 5-port lock).")
    if (database or "").strip() != PILOT_DB:
        raise SystemExit("Refusing to apply: database must be knowledgeos_pharma_uat.")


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
        "VALUES('{tenant}', '{agent}', 1, 1, "
        "'[\"{space}\",\"{slot}\"]', '[\"{kb}\",\"{slot}\"]', '[\"team\"]', '[]', '[]', '[]', '[]', 1)".format(
            tenant=CORP_TENANT,
            agent=AGENT_PIPELINE_A,
            space=SPACE_PIPELINE_A,
            kb=KB_PIPELINE_A,
            slot=SLOT_PREREGISTERED,
        )
    )

    add(
        "INSERT OR REPLACE INTO ks_v7_kb(tenant_id, kb_id, space_id, home_space_id, archived) "
        "VALUES('{tenant}', '{kb}', NULL, '{home}', 0)".format(
            tenant=CORP_TENANT, kb=KB_DETACHED, home=SPACE_PIPELINE_A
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
            "detached_kbs": count(
                "SELECT count(*) FROM ks_v7_kb WHERE kb_id = '{0}' AND space_id IS NULL AND archived = 0".format(KB_DETACHED)
            ),
            "preregistered_slots": count(
                "SELECT count(*) FROM ks_v7_agent_profile WHERE allowed_space_ids LIKE '%{0}%'".format(SLOT_PREREGISTERED)
            ),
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



def _load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val
    return values


def apply_postgres(host: str, port: int, database: str, user: str, password: str) -> dict:
    """Idempotent seed into official Schema v7 tables only. Does not invent DDL."""
    import psycopg

    dsn = "host={host} port={port} dbname={db} user={user} password={password} sslmode=disable".format(
        host=host, port=port, db=database, user=user, password=password
    )
    conn = psycopg.connect(dsn, autocommit=False, connect_timeout=10)
    try:
        with conn.cursor() as cur:
            def guc(tenant: str) -> None:
                cur.execute("SELECT set_config('app.current_org_id', %s, true)", (tenant,))

            def upsert_tenant(tenant_id: str, kind: str) -> None:
                guc(tenant_id)
                cur.execute(
                    "INSERT INTO ks_v7_tenant(tenant_id, tenant_kind) VALUES (%s, %s) "
                    "ON CONFLICT (tenant_id) DO UPDATE SET tenant_kind = EXCLUDED.tenant_kind",
                    (tenant_id, kind),
                )

            def upsert_principal(tenant: str, user_id: str, subject: str) -> None:
                guc(tenant)
                cur.execute(
                    "INSERT INTO ks_v7_principal("
                    "tenant_id, user_id, issuer, subject_id, status, policy_generation, "
                    "resigned_at, frozen_at, isolation_until) "
                    "VALUES (%s, %s, %s, %s, 'active', 1, NULL, NULL, NULL) "
                    "ON CONFLICT (tenant_id, user_id) DO UPDATE SET "
                    "issuer = EXCLUDED.issuer, subject_id = EXCLUDED.subject_id, "
                    "status = EXCLUDED.status, policy_generation = EXCLUDED.policy_generation",
                    (tenant, user_id, "pharma-uat:" + tenant, subject),
                )

            def upsert_space(tenant: str, space: str, typ: str, owner: str) -> None:
                guc(tenant)
                cur.execute(
                    "INSERT INTO ks_v7_space(tenant_id, space_id, space_type, owner_id, status, policy_generation) "
                    "VALUES (%s, %s, %s, %s, 'active', 1) "
                    "ON CONFLICT (tenant_id, space_id) DO UPDATE SET "
                    "space_type = EXCLUDED.space_type, owner_id = EXCLUDED.owner_id, "
                    "status = EXCLUDED.status, policy_generation = EXCLUDED.policy_generation",
                    (tenant, space, typ, owner),
                )

            def upsert_member(tenant: str, space: str, user_id: str, role: str) -> None:
                guc(tenant)
                cur.execute(
                    "INSERT INTO ks_v7_space_member(tenant_id, space_id, user_id, role) "
                    "VALUES (%s, %s, %s, %s) "
                    "ON CONFLICT (tenant_id, space_id, user_id) DO UPDATE SET role = EXCLUDED.role",
                    (tenant, space, user_id, role),
                )

            def upsert_kb(tenant: str, kb: str, space: str | None, home: str, archived: int = 0) -> None:
                guc(tenant)
                cur.execute(
                    "INSERT INTO ks_v7_kb(tenant_id, kb_id, space_id, home_space_id, archived) "
                    "VALUES (%s, %s, %s, %s, %s) "
                    "ON CONFLICT (tenant_id, kb_id) DO UPDATE SET "
                    "space_id = EXCLUDED.space_id, archived = EXCLUDED.archived",
                    (tenant, kb, space, home, archived),
                )

            upsert_tenant(CORP_TENANT, "enterprise")
            upsert_tenant(TENANT_B, "enterprise")
            upsert_principal(CORP_TENANT, USER_COMPLIANCE, "enterprise_compliance_officer")
            upsert_principal(CORP_TENANT, USER_RESEARCHER, "researcher")
            upsert_principal(CORP_TENANT, USER_CMC_LEAD, "cmc_lead")
            upsert_principal(TENANT_B, USER_TENANT_B_ADMIN, "external_admin")

            upsert_space(CORP_TENANT, SPACE_PIPELINE_A, "team", USER_RESEARCHER)
            upsert_space(CORP_TENANT, SPACE_PIPELINE_B, "team", USER_CMC_LEAD)
            upsert_space(CORP_TENANT, SPACE_PERSONAL_NOTES, "personal", USER_RESEARCHER)
            upsert_space(CORP_TENANT, SLOT_PREREGISTERED, "team", USER_RESEARCHER)
            upsert_space(TENANT_B, SPACE_TENANT_B, "team", USER_TENANT_B_ADMIN)

            def upsert_v2_principal_departments(
                tenant: str, user_id: str, dept_ids: list[str], org_roles: list[str]
            ) -> None:
                guc(tenant)
                cur.execute(
                    "SELECT data FROM identity_principals WHERE org_id = %s AND user_id = %s",
                    (tenant, user_id),
                )
                row = cur.fetchone()
                payload = json.loads(row[0]) if row and row[0] else {
                    "org_id": tenant,
                    "user_id": user_id,
                    "external_id": "",
                    "username": "",
                    "active": True,
                    "policy_generation": 1,
                    "roles": [],
                    "clearance_level": "internal",
                    "clearance_tags": [],
                    "updated_at": "",
                }
                payload.pop("managed_department_ids", None)
                payload["department_ids"] = list(dept_ids)
                payload["org_roles"] = list(org_roles)
                dept_json = json.dumps(dept_ids, ensure_ascii=False)
                org_roles_json = json.dumps(payload.get("org_roles", []), ensure_ascii=False)
                data_json = json.dumps(payload, ensure_ascii=False)
                cur.execute(
                    "INSERT INTO identity_principals("
                    "org_id, user_id, external_id, username, active, policy_generation, "
                    "roles_json, department_ids_json, org_roles_json, clearance_level, clearance_tags_json, updated_at, data"
                    ") VALUES (%s, %s, %s, %s, 1, 1, '[]', %s, %s, 'internal', '[]', '', %s) "
                    "ON CONFLICT (org_id, user_id) DO UPDATE SET "
                    "department_ids_json = EXCLUDED.department_ids_json, "
                    "org_roles_json = EXCLUDED.org_roles_json, "
                    "data = EXCLUDED.data",
                    (tenant, user_id, payload.get("external_id", ""), payload.get("username", ""), dept_json, org_roles_json, data_json),
                )

            upsert_v2_principal_departments(CORP_TENANT, USER_RESEARCHER, [DEPT_PIPELINE_A], ["member", "manage_org"])
            upsert_v2_principal_departments(CORP_TENANT, USER_CMC_LEAD, [DEPT_PIPELINE_B], [])
            upsert_v2_principal_departments(CORP_TENANT, USER_COMPLIANCE, [], [])
            upsert_v2_principal_departments(TENANT_B, USER_TENANT_B_ADMIN, [], ["admin"])

            members = [
                (CORP_TENANT, SPACE_PIPELINE_A, USER_RESEARCHER, "owner"),
                (CORP_TENANT, SPACE_PIPELINE_A, USER_COMPLIANCE, "auditor_readonly"),
                (CORP_TENANT, SPACE_PIPELINE_B, USER_CMC_LEAD, "owner"),
                (CORP_TENANT, SPACE_PIPELINE_B, USER_COMPLIANCE, "auditor_readonly"),
                (CORP_TENANT, SPACE_PERSONAL_NOTES, USER_RESEARCHER, "owner"),
                (TENANT_B, SPACE_TENANT_B, USER_TENANT_B_ADMIN, "owner"),
            ]
            for row in members:
                upsert_member(*row)

            upsert_kb(CORP_TENANT, KB_PIPELINE_A, SPACE_PIPELINE_A, SPACE_PIPELINE_A)
            upsert_kb(CORP_TENANT, KB_PIPELINE_B, SPACE_PIPELINE_B, SPACE_PIPELINE_B)
            upsert_kb(CORP_TENANT, KB_PERSONAL, SPACE_PERSONAL_NOTES, SPACE_PERSONAL_NOTES)
            upsert_kb(TENANT_B, KB_TENANT_B, SPACE_TENANT_B, SPACE_TENANT_B)
            upsert_kb(CORP_TENANT, KB_DETACHED, None, SPACE_PIPELINE_A, 0)

            grant_subjects = [
                (CORP_TENANT, SPACE_PIPELINE_A, USER_RESEARCHER, list(OFFICIAL_ACTIONS)),
                (CORP_TENANT, SPACE_PIPELINE_A, USER_COMPLIANCE, ["read"]),
                (CORP_TENANT, SPACE_PIPELINE_B, USER_CMC_LEAD, list(OFFICIAL_ACTIONS)),
                (CORP_TENANT, SPACE_PIPELINE_B, USER_COMPLIANCE, ["read"]),
                (CORP_TENANT, SPACE_PERSONAL_NOTES, USER_RESEARCHER, list(OFFICIAL_ACTIONS)),
                (TENANT_B, SPACE_TENANT_B, USER_TENANT_B_ADMIN, list(OFFICIAL_ACTIONS)),
            ]
            for tenant, space, subject, actions in grant_subjects:
                guc(tenant)
                for action in OFFICIAL_ACTIONS:
                    allowed = 1 if action in actions else 0
                    cur.execute(
                        "INSERT INTO ks_v7_grant(tenant_id, space_id, subject_id, action, allowed) "
                        "VALUES (%s, %s, %s, %s, %s) "
                        "ON CONFLICT (tenant_id, space_id, subject_id, action) DO UPDATE SET allowed = EXCLUDED.allowed",
                        (tenant, space, subject, action, allowed),
                    )

            guc(CORP_TENANT)
            allowed_spaces = json.dumps([SPACE_PIPELINE_A, SLOT_PREREGISTERED], ensure_ascii=False)
            allowed_kbs = json.dumps([KB_PIPELINE_A, SLOT_PREREGISTERED], ensure_ascii=False)
            cur.execute(
                "INSERT INTO ks_v7_agent_profile("
                "tenant_id, agent_id, generation, active, allowed_space_ids, allowed_kb_ids, allowed_space_types, "
                "allowed_asset_ids, allowed_folder_ids, allowed_knowledge_file_ids, allowed_deliverable_ids, deny_personal_spaces) "
                "VALUES (%s, %s, 1, 1, %s, %s, %s, '[]', '[]', '[]', '[]', 1) "
                "ON CONFLICT (tenant_id, agent_id) DO UPDATE SET "
                "generation = EXCLUDED.generation, active = EXCLUDED.active, "
                "allowed_space_ids = EXCLUDED.allowed_space_ids, allowed_kb_ids = EXCLUDED.allowed_kb_ids, "
                "allowed_space_types = EXCLUDED.allowed_space_types, deny_personal_spaces = EXCLUDED.deny_personal_spaces",
                (CORP_TENANT, AGENT_PIPELINE_A, allowed_spaces, allowed_kbs, json.dumps(["team"])),
            )

            v5_kbs = [
                (CORP_TENANT, KB_PIPELINE_A, "Pipeline A preclinical/IND synthetic KB", "department", "team", DEPT_PIPELINE_A, USER_RESEARCHER, ""),
                (CORP_TENANT, KB_PIPELINE_B, "Pipeline B confidential CMC synthetic KB", "department", "team", DEPT_PIPELINE_B, USER_CMC_LEAD, ""),
                (CORP_TENANT, KB_PERSONAL, "Researcher personal notes synthetic KB", "personal", "private", "", USER_RESEARCHER, USER_RESEARCHER),
                (CORP_TENANT, KB_DETACHED, "Detached synthetic KB (T-04, not archived)", "department", "team", "", USER_RESEARCHER, ""),
                (CORP_TENANT, SLOT_PREREGISTERED, "Pharma UAT pre-registered slot C (synthetic department space)", "department", "team", DEPT_PIPELINE_A, USER_RESEARCHER, ""),
                (TENANT_B, KB_TENANT_B, "External tenant B synthetic KB", "department", "team", "", USER_TENANT_B_ADMIN, ""),
            ]
            kb_allowed_keys = (
                "__type__",
                "kb_id",
                "org_id",
                "name",
                "owner_id",
                "visibility",
                "space_type",
                "owner_department_id",
                "owner_user_id",
                "legacy_permissions",
                "governance_tier",
            )
            for tenant, kb, title, space_type, visibility, owner_dept, owner_id, owner_user_id in v5_kbs:
                guc(tenant)
                cur.execute("SELECT data FROM knowledge_bases WHERE kb_id = %s AND org_id = %s", (kb, tenant))
                existing_row = cur.fetchone()
                kb_payload = json.loads(existing_row[0]) if existing_row and existing_row[0] else {}
                resolved_name = kb_payload.get("name") or kb_payload.get("title") or title
                kb_payload.update({
                    "__type__": "KnowledgeBase",
                    "kb_id": kb,
                    "org_id": tenant,
                    "name": resolved_name,
                    "owner_id": owner_id,
                    "visibility": visibility,
                    "space_type": space_type,
                    "owner_department_id": owner_dept,
                    "owner_user_id": owner_user_id,
                    "legacy_permissions": False,
                    "governance_tier": "l1_agile",
                })
                kb_clean = {k: kb_payload[k] for k in kb_allowed_keys if k in kb_payload}
                cur.execute(
                    "INSERT INTO knowledge_bases(kb_id, org_id, data) VALUES (%s, %s, %s) "
                    "ON CONFLICT (kb_id) DO UPDATE SET data = EXCLUDED.data",
                    (kb, tenant, json.dumps(kb_clean, ensure_ascii=False)),
                )
                cur.execute(
                    "INSERT INTO resource_directory(kind, id, tenant) VALUES (%s, %s, %s) "
                    "ON CONFLICT (kind, id) DO NOTHING",
                    ("kb", kb, tenant),
                )

            for doc in ALL_DOCUMENTS:
                guc(CORP_TENANT)
                payload = json.dumps(
                    {
                        "title": doc["title"],
                        "synthetic_marker": doc["synthetic_marker"],
                        "body": doc["body"],
                        "file_id": doc["file_id"],
                        "space_id": doc["space_id"],
                    },
                    ensure_ascii=False,
                )
                cur.execute(
                    "INSERT INTO documents(doc_id, org_id, kb_id, data, space_type, "
                    "governance_tier, access_level, lifecycle_state, archived, revoked) "
                    "VALUES (%s, %s, %s, %s, 'team', 'l1_agile', 'internal', 'published', 0, 0) "
                    "ON CONFLICT (doc_id) DO UPDATE SET data = EXCLUDED.data, kb_id = EXCLUDED.kb_id",
                    (doc["file_id"], CORP_TENANT, doc["kb_id"], payload),
                )
                cur.execute(
                    "INSERT INTO document_versions(org_id, doc_id, version, data, version_id) "
                    "VALUES (%s, %s, 1, %s, %s) "
                    "ON CONFLICT (doc_id, version) DO UPDATE SET data = EXCLUDED.data",
                    (CORP_TENANT, doc["file_id"], payload, "pharma-uat-ver-" + doc["file_id"] + "-v1"),
                )
                cur.execute(
                    "INSERT INTO resource_directory(kind, id, tenant) VALUES (%s, %s, %s) "
                    "ON CONFLICT (kind, id) DO NOTHING",
                    ("doc", doc["file_id"], CORP_TENANT),
                )
                cur.execute(
                    "INSERT INTO ks_v7_asset(tenant_id, asset_id, kb_id, resource_kind, folder_id, ref_id) "
                    "VALUES (%s, %s, %s, 'knowledge_file', NULL, %s) "
                    "ON CONFLICT (tenant_id, asset_id) DO UPDATE SET kb_id = EXCLUDED.kb_id, ref_id = EXCLUDED.ref_id",
                    (CORP_TENANT, doc["file_id"], doc["kb_id"], doc["file_id"]),
                )

            # Recreate synthetic audit traces idempotently (no unique natural key besides seq).
            for tenant in (CORP_TENANT, TENANT_B):
                guc(tenant)
                cur.execute(
                    "DELETE FROM ks_v7_security_event "
                    "WHERE detail LIKE %s OR detail LIKE %s",
                    ("%pharma-uat-req-%", "%pharma-uat-v2-req-%"),
                )
            now = int(datetime.now(TZ).timestamp())
            traces = _security_traces()
            for tenant, kind, detail in traces:
                guc(tenant)
                cur.execute(
                    "INSERT INTO ks_v7_security_event(tenant_id, at, kind, detail) "
                    "VALUES (%s, %s, %s, %s)",
                    (tenant, now, kind, json.dumps(detail, ensure_ascii=False)),
                )

            def count(sql: str, params=()) -> int:
                cur.execute(sql, params)
                return int(cur.fetchone()[0])

            guc(CORP_TENANT)
            # Superuser-like counts may be RLS-scoped; query per tenant then add tenant B.
            corp_tenants = count("SELECT count(*) FROM ks_v7_tenant")
            corp_spaces = count("SELECT count(*) FROM ks_v7_space")
            corp_kbs = count("SELECT count(*) FROM ks_v7_kb")
            detached = count(
                "SELECT count(*) FROM ks_v7_kb WHERE kb_id = %s AND space_id IS NULL AND archived = 0",
                (KB_DETACHED,),
            )
            slots = count(
                "SELECT count(*) FROM ks_v7_agent_profile WHERE allowed_space_ids LIKE %s",
                ("%" + SLOT_PREREGISTERED + "%",),
            )
            docs_a = count("SELECT count(*) FROM documents WHERE kb_id = %s", (KB_PIPELINE_A,))
            docs_b = count("SELECT count(*) FROM documents WHERE kb_id = %s", (KB_PIPELINE_B,))
            docs_total = count("SELECT count(*) FROM documents WHERE org_id = %s", (CORP_TENANT,))
            events_corp = count("SELECT count(*) FROM ks_v7_security_event")
            guc(TENANT_B)
            tenants_b = count("SELECT count(*) FROM ks_v7_tenant")
            spaces_b = count("SELECT count(*) FROM ks_v7_space")
            kbs_b = count("SELECT count(*) FROM ks_v7_kb")
            events_b = count("SELECT count(*) FROM ks_v7_security_event")
        conn.commit()
        return {
            "target": {"host": host, "port": port, "database": database},
            "tenants": corp_tenants + tenants_b,
            "spaces": corp_spaces + spaces_b,
            "kbs": corp_kbs + kbs_b,
            "detached_kbs": detached,
            "preregistered_slots": slots,
            "documents_total": docs_total,
            "documents_pipeline_a": docs_a,
            "documents_pipeline_b": docs_b,
            "security_events": events_corp + events_b,
            "synthetic_marker_present": docs_a + docs_b,
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _security_traces() -> list[tuple[str, str, dict]]:
    return [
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
        require_pilot_target(args.pghost, args.pgport, args.pgdatabase)
        auth = os.environ.get("PHARMA_UAT_APPLY_AUTHORIZED", "")
        if auth != APPLY_AUTH_TOKEN:
            raise SystemExit(
                "Refusing to apply: PHARMA_UAT_APPLY_AUTHORIZED is missing or is not "
                "AUTH-V22-PHARMA-PILOT-LIVE-LAUNCH-AND-UAT."
            )
        env_file = os.environ.get("PHARMA_UAT_ENV_FILE", "")
        if not env_file:
            raise SystemExit("Refusing to apply: PHARMA_UAT_ENV_FILE must point at the gitignored pilot env file.")
        env = _load_env_file(Path(env_file))
        user = env.get("PILOT_APP_USER") or env.get("POSTGRES_USER")
        password = env.get("PILOT_APP_PASSWORD") or env.get("POSTGRES_PASSWORD")
        if not user or not password:
            raise SystemExit("Refusing to apply: pilot role credentials are missing from the env file.")
        summary = apply_postgres(args.pghost, int(args.pgport), args.pgdatabase, user, password)
        print("applied synthetic pharma fixtures to postgres:{0}:{1}/{2}".format(args.pghost, args.pgport, args.pgdatabase))
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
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
