#!/usr/bin/env python3
"""KnowledgeOS Ops Console V1 — loopback web prototype for pharma IT / compliance review.

Zero hardcoded secrets. Credentials are loaded at runtime from the gitignored
staging env file or from environment variables. Official Staging is read-only.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from policy import (
    AGENT_CEILING_RULES,
    CIRCUIT_BREAKER_STATES,
    FIVE_LAYERS,
    OFFICIAL_ACTIONS,
    PERSONAL_SPACE_MATRIX,
    RESERVED_TITLES,
    RESERVED_TITLES_ZH,
    TITLE_MAPPING_NOTE,
    V21_HEADER_TO_KEY,
)

TZ = ZoneInfo("Asia/Shanghai")
HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE.parent
STATIC_DIR = HERE / "static"
OFFICIAL_CONTAINER = "knowledgeos-v21-staging-postgres"
OFFICIAL_DB = "knowledgeos_v21_staging"
OFFICIAL_PG_PORT = 55432
POSTGRES_SUPERUSER = "postgres"


def ops_root() -> Path:
    return Path(os.environ.get("KNOWLEDGEOS_OPS_ROOT") or DEFAULT_ROOT).resolve()


def env_file_path() -> Path:
    override = os.environ.get("KNOWLEDGEOS_OPS_ENV_FILE")
    if override:
        return Path(override).expanduser()
    return ops_root() / "staging" / ".env.staging"


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value
    return values


def redact_env_presence() -> dict:
    path = env_file_path()
    loaded = load_env_file(path)
    return {
        "path": str(path),
        "exists": path.is_file(),
        "readable": os.access(path, os.R_OK) if path.exists() else False,
        "gitignored_expected": True,
        "keys_present": sorted(loaded.keys()),
        "value_count": len(loaded),
        "note": "密钥值不会出现在本控制台 API 或日志中。",
    }


def now_iso() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S %Z")


def read_freeze() -> dict:
    path = ops_root() / "pinned-releases" / "v2.1-freeze.json"
    text = path.read_text(encoding="utf-8")
    data = json.loads(text)
    digest = __import__("hashlib").sha256(path.read_bytes()).hexdigest()
    sdk = data["anchors"]["knowledge-sdk"]
    vp = data["anchors"]["openbot-vp"]
    return {
        "path": str(path.relative_to(ops_root())),
        "sha256": digest,
        "pin_id": data.get("pin_id"),
        "authorized_by": data.get("authorized_by"),
        "governance_order": data.get("governance_order"),
        "timezone": data.get("timezone"),
        "product_repos_write_authorized": data.get("product_repos_write_authorized"),
        "schema_v7_prod_migration_authorized": data.get("schema_v7_prod_migration_authorized"),
        "schema_v8_v9_ddl_authorized": data.get("schema_v8_v9_ddl_authorized"),
        "prod_data_export_by_agents": data.get("prod_data_export_by_agents"),
        "EXPERIMENTAL_V3_ENABLED": data.get("EXPERIMENTAL_V3_ENABLED"),
        "triple": {
            "knowledge_sdk": sdk.get("commit"),
            "openbot_vp": vp.get("commit"),
            "postgres_schema_sql_sha256": sdk.get("postgres_schema.sql", {}).get("sha256"),
        },
        "historical": {
            "knowledge_sdk": [
                data["historical_anchors"]["knowledge-sdk"]["commit"],
                data["historical_anchors"]["knowledge-sdk"]["prior_historical"]["commit"],
                data["historical_anchors"]["knowledge-sdk"]["prior_historical"]["prior_historical"]["commit"],
            ],
            "openbot_vp": data["historical_anchors"]["openbot-vp"]["commit"],
        },
    }


def curl_http(url: str, timeout: float = 3.0) -> dict:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(2048).decode("utf-8", errors="replace")
            return {"url": url, "ok": 200 <= resp.status < 300, "http_code": resp.status, "body_preview": body[:500]}
    except urllib.error.HTTPError as exc:
        body = exc.read(1024).decode("utf-8", errors="replace") if exc.fp else ""
        return {"url": url, "ok": False, "http_code": exc.code, "body_preview": body[:500], "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"url": url, "ok": False, "http_code": 0, "body_preview": "", "error": str(exc)}


def docker_inspect(container: str) -> dict:
    proc = subprocess.run(
        ["docker", "inspect", "--format", "{{json .}}", container],
        text=True,
        capture_output=True,
        timeout=8,
    )
    if proc.returncode != 0:
        return {"name": container, "running": False, "health": "unavailable", "error": (proc.stderr or "").strip()[:300]}
    obj = json.loads(proc.stdout)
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
    }


def psql(sql: str, database: str = OFFICIAL_DB, tuples_only: bool = True) -> tuple[bool, str]:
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
    proc = subprocess.run(cmd, input=sql, text=True, capture_output=True, timeout=30)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[:500]
        # Never echo a line that looks like a password assignment.
        if "PASSWORD" in err.upper() or "password=" in err.lower():
            err = "psql failed (details suppressed to avoid leaking credentials)"
        return False, err
    return True, proc.stdout


def parse_rows(raw: str, columns: list[str]) -> list[dict]:
    rows = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        rec = {}
        for idx, col in enumerate(columns):
            rec[col] = parts[idx] if idx < len(parts) else ""
        rows.append(rec)
    return rows


def query_schema_meta() -> dict:
    ok, raw = psql(
        "SELECT tenant_id, key, value FROM ks_v7_meta ORDER BY tenant_id, key;"
    )
    if not ok:
        return {"ok": False, "error": raw}
    rows = parse_rows(raw, ["tenant_id", "key", "value"])
    ok2, raw2 = psql("SELECT version, name, applied_at::text FROM schema_migrations ORDER BY version;")
    migrations = parse_rows(raw2, ["version", "name", "applied_at"]) if ok2 else []
    return {"ok": True, "ks_v7_meta": rows, "schema_migrations": migrations}


def view_health() -> dict:
    freeze = read_freeze()
    pg = docker_inspect("knowledgeos-v21-staging-postgres")
    qd = docker_inspect("knowledgeos-v21-staging-qdrant")
    ready = curl_http("http://127.0.0.1:16333/readyz")
    sdk_health = curl_http("http://127.0.0.1:18210/v1/health")
    sdk_ready = curl_http("http://127.0.0.1:18210/v1/ready")
    schema = query_schema_meta()
    degraded = []
    if not pg.get("running") or pg.get("health") != "healthy":
        degraded.append("postgres")
    if not qd.get("running") or qd.get("health") != "healthy" or not ready.get("ok"):
        degraded.append("qdrant")
    if not sdk_health.get("ok") or not sdk_ready.get("ok"):
        degraded.append("knowledge-sdk-18210")
    if not schema.get("ok"):
        degraded.append("schema_query")
    return {
        "captured_at": now_iso(),
        "freeze": freeze,
        "probes": {
            "postgres_55432": pg,
            "qdrant_16333_readyz": ready,
            "qdrant_container": qd,
            "sdk_18210_health": sdk_health,
            "sdk_18210_ready": sdk_ready,
        },
        "schema": schema,
        "degraded": degraded,
        "all_core_data_plane_healthy": "postgres" not in degraded and "qdrant" not in degraded,
        "credentials": redact_env_presence(),
        "bind_note": "控制台仅监听 127.0.0.1。18210 未授权本包重挂；若其探活失败，冻结钉与已成功探针仍会显示。",
    }


def view_permissions() -> dict:
    inventory = {"ok": False}
    ok, raw = psql(
        "SELECT 'tenants' AS k, count(*)::text FROM ks_v7_tenant "
        "UNION ALL SELECT 'principals', count(*)::text FROM ks_v7_principal "
        "UNION ALL SELECT 'spaces', count(*)::text FROM ks_v7_space "
        "UNION ALL SELECT 'space_members', count(*)::text FROM ks_v7_space_member "
        "UNION ALL SELECT 'kbs', count(*)::text FROM ks_v7_kb "
        "UNION ALL SELECT 'grants', count(*)::text FROM ks_v7_grant "
        "UNION ALL SELECT 'denies', count(*)::text FROM ks_v7_deny "
        "UNION ALL SELECT 'agents', count(*)::text FROM ks_v7_agent_profile;"
    )
    space_types = []
    agents = []
    if ok:
        counts = {row["k"]: int(row["n"]) for row in parse_rows(raw, ["k", "n"])}
        ok_s, raw_s = psql(
            "SELECT space_type, status, count(*)::text FROM ks_v7_space GROUP BY 1,2 ORDER BY 1,2;"
        )
        if ok_s:
            space_types = [
                {"space_type": r["space_type"], "status": r["status"], "count": int(r["count"])}
                for r in parse_rows(raw_s, ["space_type", "status", "count"])
            ]
        ok_a, raw_a = psql(
            "SELECT deny_personal_spaces::text, active::text, count(*)::text "
            "FROM ks_v7_agent_profile GROUP BY 1,2 ORDER BY 1,2;"
        )
        if ok_a:
            agents = [
                {
                    "deny_personal_spaces": r["deny_personal_spaces"] == "1",
                    "active": r["active"] == "1",
                    "count": int(r["count"]),
                }
                for r in parse_rows(raw_a, ["deny_personal_spaces", "active", "count"])
            ]
        inventory = {"ok": True, "counts": counts, "spaces_by_type_status": space_types, "agents_by_flag": agents}
    else:
        inventory = {"ok": False, "error": raw}
    titles = [
        {"id": tid, "official_en": RESERVED_TITLES[tid], "zh": RESERVED_TITLES_ZH[tid]}
        for tid in sorted(RESERVED_TITLES, key=lambda x: int(x.split("-")[1]))
    ]
    return {
        "captured_at": now_iso(),
        "title_mapping_note": TITLE_MAPPING_NOTE,
        "layers": list(FIVE_LAYERS),
        "official_actions": list(OFFICIAL_ACTIONS),
        "reserved_titles": titles,
        "personal_space_isolation_matrix": PERSONAL_SPACE_MATRIX,
        "agent_ceiling_rules": AGENT_CEILING_RULES,
        "live_inventory": inventory,
        "official_t08": {"id": "T-08", "official_en": RESERVED_TITLES["T-08"], "zh": RESERVED_TITLES_ZH["T-08"]},
        "personal_isolation_official_cases": ["T-05", "T-06", "T-07", "T-10"],
    }


def _is_denied_security(kind: str, detail: str) -> bool:
    blob = "{0} {1}".format(kind, detail).upper()
    return "PERMISSION_DENIED" in blob or " HTTP 403" in blob or blob.startswith("403") or "\"403\"" in blob or "STATUS\":403" in blob or "STATUS: 403" in blob


def _is_denied_audit(decision: str, reason: str) -> bool:
    blob = "{0} {1}".format(decision, reason).upper()
    return decision.lower() == "deny" or "DENIED" in blob or "PERMISSION_DENIED" in blob


def fetch_security_events(query: str, denied_only: bool, limit: int) -> tuple[bool, list[dict] | str]:
    ok, raw = psql(
        "SELECT seq::text, tenant_id, at::text, kind, detail "
        "FROM ks_v7_security_event ORDER BY seq DESC LIMIT 500;"
    )
    if not ok:
        return False, raw
    rows = []
    q = (query or "").strip().lower()
    for rec in parse_rows(raw, ["seq", "tenant_id", "at", "kind", "detail"]):
        keys = {}
        try:
            parsed = json.loads(rec["detail"]) if rec["detail"] else {}
            if isinstance(parsed, dict):
                for _header, key in V21_HEADER_TO_KEY:
                    if key in parsed:
                        keys[key] = parsed.get(key)
                rec["path"] = parsed.get("path")
                rec["method"] = parsed.get("method")
                rec["request_id"] = parsed.get("request_id")
        except json.JSONDecodeError:
            parsed = None
        rec["v21_keys"] = keys
        rec["seven_keys_complete"] = len(keys) == 7
        rec["permission_denied"] = _is_denied_security(rec.get("kind") or "", rec.get("detail") or "")
        rec["seq"] = int(rec["seq"]) if rec["seq"] else 0
        rec["source"] = "ks_v7_security_event"
        hay = " ".join(
            [
                rec.get("tenant_id") or "",
                rec.get("kind") or "",
                rec.get("detail") or "",
                rec.get("path") or "",
                rec.get("method") or "",
                " ".join(str(v) for v in keys.values()),
            ]
        ).lower()
        if q and q not in hay:
            continue
        if denied_only and not rec["permission_denied"]:
            continue
        rows.append(rec)
        if len(rows) >= limit:
            break
    return True, rows


def fetch_legacy_audit(query: str, denied_only: bool, limit: int) -> tuple[bool, list[dict] | str]:
    ok, raw = psql(
        "SELECT event_id, org_id, occurred_at, actor_id, agent_id, action, "
        "decision_effect, reason_code, policy_generation, resource_uri, doc_id "
        "FROM audit_events ORDER BY occurred_at DESC LIMIT 500;"
    )
    if not ok:
        return False, raw
    rows = []
    q = (query or "").strip().lower()
    for rec in parse_rows(
        raw,
        [
            "event_id",
            "org_id",
            "occurred_at",
            "actor_id",
            "agent_id",
            "action",
            "decision_effect",
            "reason_code",
            "policy_generation",
            "resource_uri",
            "doc_id",
        ],
    ):
        rec["source"] = "audit_events"
        rec["permission_denied"] = _is_denied_audit(rec.get("decision_effect") or "", rec.get("reason_code") or "")
        hay = " ".join(str(v or "") for v in rec.values()).lower()
        if q and q not in hay:
            continue
        if denied_only and not rec["permission_denied"]:
            continue
        rows.append(rec)
        if len(rows) >= limit:
            break
    return True, rows


def try_audit_api() -> dict:
    url = os.environ.get("KNOWLEDGEOS_AUDIT_EVENTS_URL", "http://127.0.0.1:18210/v2/audit/events")
    result = curl_http(url)
    result["attempted"] = True
    result["note"] = (
        "团队 A 的 GET /v2/audit/events 在当前冻结钉 v2 路由表中未必已挂载；"
        "18210 未在线或返回非 2xx 时，控制台回退到 ks_v7_security_event / audit_events 只读查询。"
    )
    return result


def view_audit(query: str = "", denied_only: bool = False, limit: int = 100, source: str = "all") -> dict:
    limit = max(1, min(int(limit or 100), 500))
    security_ok, security = fetch_security_events(query, denied_only, limit)
    legacy_ok, legacy = fetch_legacy_audit(query, denied_only, limit)
    return {
        "captured_at": now_iso(),
        "query": query,
        "denied_only": denied_only,
        "limit": limit,
        "seven_keys": [{"header": h, "field": k} for h, k in V21_HEADER_TO_KEY],
        "api": try_audit_api(),
        "ks_v7_security_event": {
            "ok": security_ok,
            "error": None if security_ok else security,
            "events": security if security_ok else [],
            "denied_in_page": sum(1 for ev in (security if security_ok else []) if ev.get("permission_denied")),
        },
        "audit_events": {
            "ok": legacy_ok,
            "error": None if legacy_ok else legacy,
            "events": legacy if legacy_ok else [],
            "denied_in_page": sum(1 for ev in (legacy if legacy_ok else []) if ev.get("permission_denied")),
        },
        "highlight_rule": "含 PERMISSION_DENIED、HTTP 403，或 audit_events.decision_effect=deny 的记录以红色高亮，并可导出 CSV / JSON。",
    }


def parse_switch(raw: str | None) -> str:
    if raw is None or raw == "":
        return "unset"
    val = raw.strip().lower()
    if val in {"1", "true", "yes", "on"}:
        return "true"
    if val in {"0", "false", "no", "off"}:
        return "false"
    return "non_boolean"


def view_backup() -> dict:
    evidence = ops_root() / "runbooks" / "p2-precheck" / "evidence" / "WAVE_V22_C1_BACKUP_RESTORE_EVIDENCE.json"
    ledger = None
    error = None
    if evidence.is_file():
        data = json.loads(evidence.read_text(encoding="utf-8"))
        ledger = {
            "result": data.get("result"),
            "authorization": data.get("authorization"),
            "governance_order": data.get("governance_order"),
            "backup_sha256": (data.get("backup") or {}).get("sha256"),
            "backup_bytes": (data.get("backup") or {}).get("bytes"),
            "backup_started_at": (data.get("backup") or {}).get("started_at"),
            "backup_finished_at": (data.get("backup") or {}).get("finished_at"),
            "rto_seconds": (data.get("restore") or {}).get("rto_seconds"),
            "consistency_pass": (data.get("consistency") or {}).get("pass"),
            "official_still_healthy": data.get("official_still_healthy"),
            "temporary_database": (data.get("temporary_restore_target") or {}).get("database"),
            "temporary_still_present": (data.get("temporary_restore_target") or {}).get("still_present"),
            "dump_committed": (data.get("backup") or {}).get("committed"),
            "host_path_recorded": (data.get("backup") or {}).get("host_path"),
            "gitignored": (data.get("backup") or {}).get("gitignored"),
            "source_database": (data.get("backup") or {}).get("source_database"),
        }
    else:
        error = "尚未找到冷备证据文件；请先运行 p2_precheck_backup_restore_drill.py。"

    file_env = load_env_file(env_file_path())
    observed = {
        "OPENBOT_KNOWLEDGE_SDK_V2_ENABLED": parse_switch(
            os.environ.get("OPENBOT_KNOWLEDGE_SDK_V2_ENABLED", file_env.get("OPENBOT_KNOWLEDGE_SDK_V2_ENABLED"))
        ),
        "SPACE_FAVORITES_V7_ADAPTER_ENABLED": parse_switch(
            os.environ.get("SPACE_FAVORITES_V7_ADAPTER_ENABLED", file_env.get("SPACE_FAVORITES_V7_ADAPTER_ENABLED"))
        ),
        "EXPERIMENTAL_V3_ENABLED": parse_switch(
            os.environ.get("EXPERIMENTAL_V3_ENABLED", file_env.get("EXPERIMENTAL_V3_ENABLED"))
        ),
        "schema_v7_prod_migration_authorized": parse_switch(
            os.environ.get("SCHEMA_V7_PROD_MIGRATION_AUTHORIZED", file_env.get("SCHEMA_V7_PROD_MIGRATION_AUTHORIZED"))
        ),
    }
    # Production-required posture. Observed env on this isolated host may differ for Staging v2 drills.
    production_required = {
        "OPENBOT_KNOWLEDGE_SDK_V2_ENABLED": "false_or_unset",
        "SPACE_FAVORITES_V7_ADAPTER_ENABLED": "false_or_unset",
        "EXPERIMENTAL_V3_ENABLED": "false",
        "fail_closed": True,
        "rollback_label": "0 字节熔断回退（双开关关闭 + fail-closed，不输出密钥或业务载荷）",
    }
    both_off = observed["OPENBOT_KNOWLEDGE_SDK_V2_ENABLED"] in {"false", "unset"} and observed[
        "SPACE_FAVORITES_V7_ADAPTER_ENABLED"
    ] in {"false", "unset"}
    return {
        "captured_at": now_iso(),
        "ledger_error": error,
        "ledger": ledger,
        "circuit_breaker": {
            "production_required": production_required,
            "observed_process_or_env_file": observed,
            "observed_is_zero_byte_rollback": both_off,
            "four_states": CIRCUIT_BREAKER_STATES,
            "fail_closed": True,
            "note": (
                "生产必须停留在双开关关闭 + fail-closed。"
                "本机官方隔离 Staging 既往启动记录中可能出现 enable_v2=true（仅用于已授权的 P1 联调），"
                "不得据此认为生产开关已打开。本控制台不会改写任何开关。"
            ),
        },
    }


def to_csv(rows: list[dict], fieldnames: list[str]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        flat = dict(row)
        if "v21_keys" in flat and isinstance(flat["v21_keys"], dict):
            flat.update({"v21_" + k: v for k, v in flat["v21_keys"].items()})
        if "detail" in flat and len(str(flat["detail"])) > 4000:
            flat["detail"] = str(flat["detail"])[:4000]
        writer.writerow(flat)
    return buf.getvalue()


class Handler(BaseHTTPRequestHandler):
    server_version = "KnowledgeOSOpsConsole/1.0"

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("[{0}] {1}\n".format(now_iso(), fmt % args))

    def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _fail(self, status: int, message: str) -> None:
        self._json({"ok": False, "error": message, "captured_at": now_iso()}, status)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        try:
            if path in {"/", "/index.html"}:
                return self._send_static("index.html", "text/html; charset=utf-8")
            if path == "/app.css":
                return self._send_static("app.css", "text/css; charset=utf-8")
            if path == "/app.js":
                return self._send_static("app.js", "application/javascript; charset=utf-8")
            if path == "/api/health":
                return self._json({"ok": True, "service": "knowledgeos-ops-console", "captured_at": now_iso(), "bind": "loopback"})
            if path == "/api/view/health":
                return self._json(view_health())
            if path == "/api/view/permissions":
                return self._json(view_permissions())
            if path in {"/api/view/audit", "/api/view/audit/export"}:
                query = (qs.get("q") or [""])[0]
                denied_only = (qs.get("denied_only") or ["0"])[0] in {"1", "true", "yes"}
                limit = int((qs.get("limit") or ["100"])[0])
                data = view_audit(query=query, denied_only=denied_only, limit=limit)
                if path.endswith("/export"):
                    fmt = ((qs.get("format") or ["json"])[0] or "json").lower()
                    source = ((qs.get("source") or ["security"])[0] or "security").lower()
                    if source == "audit_events":
                        rows = data["audit_events"]["events"]
                        fields = [
                            "source",
                            "event_id",
                            "org_id",
                            "occurred_at",
                            "actor_id",
                            "agent_id",
                            "action",
                            "decision_effect",
                            "reason_code",
                            "policy_generation",
                            "resource_uri",
                            "doc_id",
                            "permission_denied",
                        ]
                    else:
                        rows = data["ks_v7_security_event"]["events"]
                        fields = [
                            "source",
                            "seq",
                            "tenant_id",
                            "at",
                            "kind",
                            "method",
                            "path",
                            "request_id",
                            "permission_denied",
                            "seven_keys_complete",
                            "detail",
                            "v21_tenant_id",
                            "v21_user_id",
                            "v21_agent_id",
                            "v21_trace_id",
                            "v21_run_id",
                            "v21_plan_id",
                            "v21_policy_generation",
                        ]
                    stamp = datetime.now(TZ).strftime("%Y%m%dT%H%M%S")
                    if fmt == "csv":
                        payload = to_csv(rows, fields).encode("utf-8-sig")
                        filename = "knowledgeos-audit-{0}.csv".format(stamp)
                        return self._send(
                            200,
                            payload,
                            "text/csv; charset=utf-8",
                            {"Content-Disposition": "attachment; filename={0}".format(filename)},
                        )
                    payload = json.dumps({"exported_at": now_iso(), "query": query, "denied_only": denied_only, "events": rows}, ensure_ascii=False, indent=2).encode("utf-8")
                    filename = "knowledgeos-audit-{0}.json".format(stamp)
                    return self._send(
                        200,
                        payload,
                        "application/json; charset=utf-8",
                        {"Content-Disposition": "attachment; filename={0}".format(filename)},
                    )
                return self._json(data)
            if path == "/api/view/backup":
                return self._json(view_backup())
            return self._fail(404, "NOT_FOUND")
        except Exception as exc:  # noqa: BLE001
            return self._fail(500, "内部错误：{0}".format(exc))

    def _send_static(self, name: str, content_type: str) -> None:
        path = (STATIC_DIR / name).resolve()
        if not str(path).startswith(str(STATIC_DIR.resolve())) or not path.is_file():
            return self._fail(404, "NOT_FOUND")
        self._send(200, path.read_bytes(), content_type)


def main() -> int:
    parser = argparse.ArgumentParser(description="KnowledgeOS Ops Console V1")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("OPS_CONSOLE_PORT", "18721")))
    args = parser.parse_args()
    if args.bind not in {"127.0.0.1", "localhost", "::1"}:
        sys.stderr.write("Refusing to bind a non-loopback address: {0}\n".format(args.bind))
        return 2
    httpd = ThreadingHTTPServer((args.bind, args.port), Handler)
    host, port = httpd.server_address[:2]
    sys.stderr.write(
        "KnowledgeOS Ops Console V1 listening on http://{0}:{1}/  (Asia/Shanghai {2})\n".format(host, port, now_iso())
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        sys.stderr.write("\nshutdown\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
