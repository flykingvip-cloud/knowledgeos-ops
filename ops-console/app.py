#!/usr/bin/env python3
"""KnowledgeOS Ops Console V1.1 — loopback web prototype for pharma IT / compliance review.

Zero hardcoded secrets. Credentials are loaded at runtime from the gitignored
staging env file or from environment variables. Official Staging is read-only.
Wave-V22-C3 aligns default probes to the Daniel 5-port lock
(55434 / 16334 / 18230 / 18240 / 18721). Official Staging 55432 / 16333 / 18210
are probed read-only and never remounted or written by this process.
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
import urllib.parse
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
from coords import (
    OFFICIAL_POSTGRES_CONTAINER,
    OFFICIAL_POSTGRES_DB,
    OFFICIAL_QDRANT_CONTAINER,
    OFFICIAL_SDK_BASE,
    PILOT_OPENBOT_BASE,
    PILOT_OPENBOT_PORT,
    PILOT_POSTGRES_CONTAINER,
    PILOT_POSTGRES_DB,
    PILOT_QDRANT_CONTAINER,
    PILOT_QDRANT_PORT,
    PILOT_SDK_BASE,
    PILOT_SDK_PORT,
    OPS_CONSOLE_PORT,
)

DEFAULT_ROOT = HERE.parent
STATIC_DIR = HERE / "static"
OFFICIAL_CONTAINER = OFFICIAL_POSTGRES_CONTAINER
OFFICIAL_DB = OFFICIAL_POSTGRES_DB
OFFICIAL_PG_PORT = 55432
POSTGRES_SUPERUSER = "postgres"
CONSOLE_VERSION = "1.1"
PILOT_CONTAINER = PILOT_POSTGRES_CONTAINER
PILOT_DB = PILOT_POSTGRES_DB

EVENT_CATEGORIES = ("空间治理", "文档入库", "RAG 检索", "收藏夹", "其他")


def ops_root() -> Path:
    return Path(os.environ.get("KNOWLEDGEOS_OPS_ROOT") or DEFAULT_ROOT).resolve()


def env_file_path() -> Path:
    override = os.environ.get("KNOWLEDGEOS_OPS_ENV_FILE")
    if override:
        return Path(override).expanduser()
    pilot_env = ops_root() / "runbooks" / "p2-precheck" / "demo-prod-pilot" / ".env.demo-prod-pilot"
    if pilot_env.is_file():
        return pilot_env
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


def sdk_base_url() -> str:
    return os.environ.get("KNOWLEDGEOS_SDK_BASE_URL", PILOT_SDK_BASE).rstrip("/")


def sdk_auth_headers() -> dict[str, str]:
    token = os.environ.get("KNOWLEDGEOS_SDK_TOKEN", "").strip()
    if not token:
        return {}
    return {"Authorization": "Bearer {0}".format(token)}


def read_freeze() -> dict:
    path = ops_root() / "pinned-releases" / "v2.1-freeze.json"
    data = json.loads(path.read_text(encoding="utf-8"))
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


def curl_http(url: str, timeout: float = 3.0, headers: dict | None = None, max_bytes: int = 2_000_000) -> dict:
    safe_headers = dict(headers or {})
    try:
        req = urllib.request.Request(url, method="GET", headers=safe_headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(max_bytes).decode("utf-8", errors="replace")
            return {"url": url, "ok": 200 <= resp.status < 300, "http_code": resp.status, "body": body, "body_preview": body[:500]}
    except urllib.error.HTTPError as exc:
        body = exc.read(1024).decode("utf-8", errors="replace") if exc.fp else ""
        return {"url": url, "ok": False, "http_code": exc.code, "body": body, "body_preview": body[:500], "error": "HTTP {0}".format(exc.code)}
    except Exception as exc:  # noqa: BLE001
        return {"url": url, "ok": False, "http_code": 0, "body": "", "body_preview": "", "error": str(exc)}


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


def psql(sql: str, database: str = PILOT_DB, container: str = PILOT_CONTAINER, tuples_only: bool = True) -> tuple[bool, str]:
    cmd = [
        "docker",
        "exec",
        "-i",
        container,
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
        row = {}
        for idx, col in enumerate(columns):
            row[col] = parts[idx] if idx < len(parts) else ""
        rows.append(row)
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
    pg = docker_inspect(PILOT_POSTGRES_CONTAINER)
    qd = docker_inspect(PILOT_QDRANT_CONTAINER)
    ready = curl_http("http://127.0.0.1:{0}/readyz".format(PILOT_QDRANT_PORT))
    sdk_health = curl_http("{0}/v1/health".format(PILOT_SDK_BASE), timeout=1.5)
    sdk_ready = curl_http("{0}/v1/ready".format(PILOT_SDK_BASE), timeout=1.5)
    openbot = curl_http("{0}/health".format(PILOT_OPENBOT_BASE), timeout=1.5)
    official_pg = docker_inspect(OFFICIAL_POSTGRES_CONTAINER)
    official_qd = docker_inspect(OFFICIAL_QDRANT_CONTAINER)
    official_ready = curl_http("http://127.0.0.1:16333/readyz")
    official_sdk_health = curl_http("{0}/v1/health".format(OFFICIAL_SDK_BASE), timeout=1.5)
    official_sdk_ready = curl_http("{0}/v1/ready".format(OFFICIAL_SDK_BASE), timeout=1.5)
    schema = query_schema_meta()
    degraded = []
    if not pg.get("running") or pg.get("health") != "healthy":
        degraded.append("postgres")
    if not qd.get("running") or qd.get("health") != "healthy" or not ready.get("ok"):
        degraded.append("qdrant")
    if not sdk_health.get("ok") or not sdk_ready.get("ok"):
        degraded.append("pilot-sdk-18230")
    if not openbot.get("ok"):
        degraded.append("pilot-openbot-18240")
    if not schema.get("ok"):
        degraded.append("schema_query")
    gov_base = sdk_base_url()
    gov = {
        "base": gov_base,
        "is_official_18210": gov_base == OFFICIAL_SDK_BASE,
        "is_pilot_18230": gov_base == PILOT_SDK_BASE,
        "ok": False,
    }
    if gov_base != PILOT_SDK_BASE:
        probe = curl_http("{0}/v1/health".format(gov_base), timeout=1.5, headers=sdk_auth_headers())
        gov["ok"] = bool(probe.get("ok"))
        gov["http_code"] = probe.get("http_code")
        if gov_base == OFFICIAL_SDK_BASE:
            gov["note"] = "治理接口被显式指向官方 18210；本控制台不会重挂该端口。"
        else:
            gov["note"] = "治理接口基址来自 KNOWLEDGEOS_SDK_BASE_URL（自检 Mock 或另行指定），不是官方 18210。"
    else:
        gov["ok"] = bool(sdk_health.get("ok"))
        gov["http_code"] = sdk_health.get("http_code")
        gov["note"] = "治理接口默认指向试点 SDK 18230；本控制台不会重挂官方 18210，也不会自行拉起 18230。"
    return {
        "captured_at": now_iso(),
        "console_version": CONSOLE_VERSION,
        "coords": {
            "postgres": {"port": 55434, "db": PILOT_DB, "container": PILOT_CONTAINER},
            "qdrant": {"port": PILOT_QDRANT_PORT, "container": PILOT_QDRANT_CONTAINER},
            "sdk": {"port": PILOT_SDK_PORT, "base": PILOT_SDK_BASE},
            "openbot": {"port": PILOT_OPENBOT_PORT, "base": PILOT_OPENBOT_BASE},
            "ops_console": {"port": OPS_CONSOLE_PORT, "url": "http://127.0.0.1:18721/"},
        },
        "freeze": freeze,
        "probes": {
            "postgres_55434": pg,
            "qdrant_16334_readyz": ready,
            "qdrant_container": qd,
            "sdk_18230_health": sdk_health,
            "sdk_18230_ready": sdk_ready,
            "openbot_18240": openbot,
            "governance_api": gov,
            "postgres_55432": official_pg,
            "qdrant_16333_readyz": official_ready,
            "official_qdrant_container": official_qd,
            "sdk_18210_health": official_sdk_health,
            "sdk_18210_ready": official_sdk_ready,
        },
        "schema": schema,
        "degraded": degraded,
        "all_core_data_plane_healthy": "postgres" not in degraded and "qdrant" not in degraded,
        "credentials": redact_env_presence(),
        "bind_note": "控制台仅监听 127.0.0.1。默认探活试点 55434 / 16334 / 18230 / 18240 / 18721。官方 Staging 55432 / 16333 / 18210 只读且不会被本包重挂或写入。",
    }


def classify_event(path: str, detail: str = "", action: str = "") -> str:
    blob = " ".join([path or "", detail or "", action or ""]).lower()
    if any(token in blob for token in ("/favorit", "/bookmark", "favorite")):
        return "收藏夹"
    if any(token in blob for token in ("/search", "/rag", "/retriev", "/query", "/ask")):
        return "RAG 检索"
    if any(token in blob for token in ("/document", "/ingest", "/upload", "/assets", "/knowledge-file", "/files")):
        return "文档入库"
    if any(token in blob for token in ("/spaces", "/kbs", "/members", "/grants", "/permission", "/bind")):
        return "空间治理"
    return "其他"


def _env_space_ids() -> list[str]:
    raw = os.environ.get("KNOWLEDGEOS_CONSOLE_SPACE_IDS", "")
    return [item.strip() for item in raw.split(",") if item.strip()]


def probe_governance_api(timeout: float = 0.6) -> dict:
    base = sdk_base_url()
    result = curl_http("{0}/v1/health".format(base), timeout=timeout, headers=sdk_auth_headers())
    result["base"] = base
    result["is_official_18210"] = base == OFFICIAL_SDK_BASE
    return result


def fetch_space_bound_kbs(space_ids: list[str]) -> dict:
    unique_ids: list[str] = []
    for item in space_ids:
        if item and item not in unique_ids:
            unique_ids.append(item)
    probe = probe_governance_api()
    if not unique_ids:
        return {
            "ok": False,
            "degraded": True,
            "reason": "NO_SPACE_ID",
            "sdk": probe,
            "spaces": [],
            "note": "未指定 space_id。可在视图中输入，或设置 KNOWLEDGEOS_CONSOLE_SPACE_IDS。SDK 离线时仍展示冻结钉与本地/官方策略矩阵。",
        }
    if not probe.get("ok"):
        return {
            "ok": False,
            "degraded": True,
            "reason": "SDK_OFFLINE",
            "sdk": probe,
            "spaces": [{"space_id": sid, "ok": False, "error": "SDK_OFFLINE", "kbs": []} for sid in unique_ids],
            "note": "GET /v2/spaces/{space_id}/kbs 不可用，已优雅降级。权限天花板、官方目录与（若可用）只读活体盘点仍可展示。",
        }
    spaces = []
    all_ok = True
    for sid in unique_ids:
        url = "{0}/v2/spaces/{1}/kbs".format(sdk_base_url(), urllib.parse.quote(sid, safe=""))
        result = curl_http(url, timeout=3.0, headers=sdk_auth_headers())
        entry: dict = {"space_id": sid, "ok": False, "http_code": result.get("http_code"), "kbs": [], "url": url}
        if result.get("ok"):
            try:
                payload = json.loads(result.get("body") or "{}")
            except json.JSONDecodeError:
                payload = {}
            kbs = payload.get("kbs") if isinstance(payload, dict) else None
            if kbs is None and isinstance(payload, list):
                kbs = payload
            entry["ok"] = True
            entry["kbs"] = kbs or []
        else:
            all_ok = False
            entry["error"] = result.get("error") or "HTTP_{0}".format(result.get("http_code"))
        spaces.append(entry)
    return {
        "ok": all_ok,
        "degraded": not all_ok,
        "reason": None if all_ok else "PARTIAL_OR_FAILED",
        "sdk": probe,
        "spaces": spaces,
        "note": "数据来自 GET /v2/spaces/{space_id}/kbs。本控制台只读展示，不执行绑定或解绑。",
    }


def view_permissions(space_ids: list[str] | None = None) -> dict:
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
                    "deny_personal_spaces": r["deny_personal_spaces"] == "1" or r["deny_personal_spaces"] == "t" or r["deny_personal_spaces"] == "true",
                    "active": r["active"] == "1" or r["active"] == "t" or r["active"] == "true",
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
    requested = list(space_ids or []) + _env_space_ids()
    bound = fetch_space_bound_kbs(requested)
    return {
        "captured_at": now_iso(),
        "console_version": CONSOLE_VERSION,
        "title_mapping_note": TITLE_MAPPING_NOTE,
        "layers": list(FIVE_LAYERS),
        "official_actions": list(OFFICIAL_ACTIONS),
        "reserved_titles": titles,
        "personal_space_isolation_matrix": PERSONAL_SPACE_MATRIX,
        "agent_ceiling_rules": AGENT_CEILING_RULES,
        "live_inventory": inventory,
        "official_t08": {"id": "T-08", "official_en": RESERVED_TITLES["T-08"], "zh": RESERVED_TITLES_ZH["T-08"]},
        "personal_isolation_official_cases": ["T-05", "T-06", "T-07", "T-10"],
        "bound_kbs": bound,
    }


def _is_denied_security(kind: str, detail: str, http_status=None) -> bool:
    blob = "{0} {1}".format(kind, detail).upper()
    if http_status == 403:
        return True
    return (
        "PERMISSION_DENIED" in blob
        or " HTTP 403" in blob
        or blob.startswith("403")
        or '"403"' in blob
        or "STATUS\":403" in blob
        or "STATUS: 403" in blob
        or "HTTP_STATUS\": 403" in blob
        or "HTTP_STATUS\":403" in blob
    )


def _is_denied_audit(decision: str, reason: str) -> bool:
    blob = "{0} {1}".format(decision, reason).upper()
    return decision.lower() == "deny" or "DENIED" in blob or "PERMISSION_DENIED" in blob


def _match_filters(path: str, method: str, http_status, path_prefix: str, method_filter: str, http_status_filter) -> bool:
    if path_prefix and not (path or "").startswith(path_prefix):
        return False
    if method_filter and (method or "").upper() != method_filter.upper():
        return False
    if http_status_filter is not None:
        try:
            current = int(http_status) if http_status not in (None, "") else None
        except (TypeError, ValueError):
            current = None
        if current != http_status_filter:
            return False
    return True


def fetch_security_events(
    query: str,
    denied_only: bool,
    limit: int,
    path_prefix: str = "",
    method_filter: str = "",
    http_status_filter=None,
    category: str = "",
) -> tuple[bool, list[dict] | str]:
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
        http_status = None
        try:
            parsed = json.loads(rec["detail"]) if rec["detail"] else {}
            if isinstance(parsed, dict):
                for _header, key in V21_HEADER_TO_KEY:
                    if key in parsed:
                        keys[key] = parsed.get(key)
                rec["path"] = parsed.get("path")
                rec["method"] = parsed.get("method")
                rec["request_id"] = parsed.get("request_id")
                rec["decision"] = parsed.get("decision")
                rec["reason_code"] = parsed.get("reason_code")
                http_status = parsed.get("http_status") or parsed.get("status")
        except json.JSONDecodeError:
            parsed = None
        rec["http_status"] = http_status
        rec["v21_keys"] = keys
        rec["seven_keys_complete"] = len(keys) == 7
        rec["permission_denied"] = _is_denied_security(rec.get("kind") or "", rec.get("detail") or "", http_status)
        rec["seq"] = int(rec["seq"]) if rec["seq"] else 0
        rec["source"] = "ks_v7_security_event"
        rec["category"] = classify_event(rec.get("path") or "", rec.get("detail") or "")
        if not _match_filters(rec.get("path") or "", rec.get("method") or "", rec.get("http_status"), path_prefix, method_filter, http_status_filter):
            continue
        if category and rec["category"] != category:
            continue
        hay = " ".join(
            [
                rec.get("tenant_id") or "",
                rec.get("kind") or "",
                rec.get("detail") or "",
                rec.get("path") or "",
                rec.get("method") or "",
                rec.get("category") or "",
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


def fetch_legacy_audit(
    query: str,
    denied_only: bool,
    limit: int,
    path_prefix: str = "",
    method_filter: str = "",
    http_status_filter=None,
    category: str = "",
) -> tuple[bool, list[dict] | str]:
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
        rec["path"] = rec.get("resource_uri") or ""
        rec["method"] = ""
        rec["http_status"] = 403 if (rec.get("decision_effect") or "").lower() == "deny" else None
        rec["permission_denied"] = _is_denied_audit(rec.get("decision_effect") or "", rec.get("reason_code") or "")
        rec["category"] = classify_event(rec.get("path") or "", rec.get("action") or "", rec.get("action") or "")
        if not _match_filters(rec.get("path") or "", rec.get("method") or "", rec.get("http_status"), path_prefix, method_filter, http_status_filter):
            continue
        if category and rec["category"] != category:
            continue
        hay = " ".join(str(v or "") for v in rec.values()).lower()
        if q and q not in hay:
            continue
        if denied_only and not rec["permission_denied"]:
            continue
        rows.append(rec)
        if len(rows) >= limit:
            break
    return True, rows


def fetch_audit_api(
    query: str,
    denied_only: bool,
    limit: int,
    path_prefix: str = "",
    method_filter: str = "",
    http_status_filter=None,
    category: str = "",
) -> dict:
    params = {"limit": str(limit)}
    if query:
        params["q"] = query
    if denied_only:
        params["denied_only"] = "1"
    if path_prefix:
        params["path_prefix"] = path_prefix
    if method_filter:
        params["method"] = method_filter
    if http_status_filter is not None:
        params["http_status"] = str(http_status_filter)
    url = "{0}/v2/audit/events?{1}".format(sdk_base_url(), urllib.parse.urlencode(params))
    result = curl_http(url, timeout=3.0, headers=sdk_auth_headers())
    result["attempted"] = True
    result["filters_sent"] = params
    result["note"] = (
        "对接 GET /v2/audit/events，支持 path_prefix、method、http_status。"
        "官方 18210 未在线或返回非 2xx 时，控制台回退到 ks_v7_security_event / audit_events，并在本地套用同一组筛选。"
    )
    events: list[dict] = []
    if result.get("ok"):
        try:
            payload = json.loads(result.get("body") or "{}")
        except json.JSONDecodeError:
            payload = {}
        raw_events = []
        if isinstance(payload, dict):
            raw_events = payload.get("events") or payload.get("items") or []
        elif isinstance(payload, list):
            raw_events = payload
        for ev in raw_events:
            if not isinstance(ev, dict):
                continue
            path = ev.get("path") or ev.get("request_path") or ""
            method = ev.get("method") or ev.get("http_method") or ""
            http_status = ev.get("http_status") or ev.get("status")
            rec = dict(ev)
            rec["path"] = path
            rec["method"] = method
            rec["http_status"] = http_status
            rec["source"] = "audit_api"
            rec["category"] = ev.get("category") or classify_event(path, json.dumps(ev, ensure_ascii=False))
            rec["permission_denied"] = bool(
                ev.get("permission_denied")
                or ev.get("decision") == "PERMISSION_DENIED"
                or http_status == 403
            )
            rec["v21_keys"] = {key: ev.get(key) for _h, key in V21_HEADER_TO_KEY if ev.get(key) not in (None, "")}
            rec["seven_keys_complete"] = len(rec["v21_keys"]) == 7
            if not _match_filters(path, method, http_status, path_prefix, method_filter, http_status_filter):
                continue
            if category and rec["category"] != category:
                continue
            if denied_only and not rec["permission_denied"]:
                continue
            if query:
                hay = " ".join(str(v) for v in rec.values()).lower()
                if query.strip().lower() not in hay:
                    continue
            events.append(rec)
        result["events"] = events
        result["denied_in_page"] = sum(1 for ev in events if ev.get("permission_denied"))
    else:
        result["events"] = []
        result["denied_in_page"] = 0
    # Do not echo response bodies that might be huge; body_preview already truncated.
    result.pop("body", None)
    return result


def group_by_category(events: list[dict]) -> dict[str, list[dict]]:
    grouped = {name: [] for name in EVENT_CATEGORIES}
    for ev in events:
        cat = ev.get("category") or "其他"
        if cat not in grouped:
            cat = "其他"
        grouped[cat].append(ev)
    return grouped


def view_audit(
    query: str = "",
    denied_only: bool = False,
    limit: int = 100,
    source: str = "all",
    path_prefix: str = "",
    method: str = "",
    http_status=None,
    category: str = "",
) -> dict:
    limit = max(1, min(int(limit or 100), 500))
    security_ok, security = fetch_security_events(query, denied_only, limit, path_prefix, method, http_status, category)
    legacy_ok, legacy = fetch_legacy_audit(query, denied_only, limit, path_prefix, method, http_status, category)
    api = fetch_audit_api(query, denied_only, limit, path_prefix, method, http_status, category)
    api_events = api.get("events") or []
    preferred = api_events if api.get("ok") else (security if security_ok else [])
    return {
        "captured_at": now_iso(),
        "console_version": CONSOLE_VERSION,
        "query": query,
        "denied_only": denied_only,
        "limit": limit,
        "filters": {
            "q": query,
            "denied_only": denied_only,
            "path_prefix": path_prefix,
            "method": method,
            "http_status": http_status,
            "category": category,
            "source": source,
            "limit": limit,
        },
        "seven_keys": [{"header": h, "field": k} for h, k in V21_HEADER_TO_KEY],
        "categories": list(EVENT_CATEGORIES),
        "api": api,
        "classified": group_by_category(preferred),
        "ks_v7_security_event": {
            "ok": security_ok,
            "error": None if security_ok else security,
            "events": security if security_ok else [],
            "denied_in_page": sum(1 for ev in (security if security_ok else []) if ev.get("permission_denied")),
            "classified": group_by_category(security if security_ok else []),
        },
        "audit_events": {
            "ok": legacy_ok,
            "error": None if legacy_ok else legacy,
            "events": legacy if legacy_ok else [],
            "denied_in_page": sum(1 for ev in (legacy if legacy_ok else []) if ev.get("permission_denied")),
        },
    }


def parse_switch(raw: str | None) -> str:
    if raw is None or raw == "":
        return "unset"
    lowered = raw.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return "true"
    if lowered in {"0", "false", "no", "off"}:
        return "false"
    return "other"


def view_backup() -> dict:
    evidence = ops_root() / "runbooks" / "p2-precheck" / "evidence" / "WAVE_V22_C1_BACKUP_RESTORE_EVIDENCE.json"
    ledger = None
    ledger_error = None
    if evidence.is_file():
        try:
            data = json.loads(evidence.read_text(encoding="utf-8"))
            consistency = data.get("consistency") or {}
            backup = data.get("backup") or {}
            restore = data.get("restore") or {}
            temporary = data.get("temporary_restore_target") or {}
            ledger = {
                "result": data.get("result"),
                "authorization": data.get("authorization"),
                "governance_order": data.get("governance_order"),
                "backup_sha256": backup.get("sha256"),
                "backup_bytes": backup.get("bytes"),
                "backup_started_at": backup.get("started_at"),
                "backup_finished_at": backup.get("finished_at"),
                "rto_seconds": restore.get("rto_seconds"),
                "consistency_pass": consistency.get("pass") if consistency.get("pass") is not None else consistency.get("consistent"),
                "official_still_healthy": data.get("official_still_healthy"),
                "temporary_database": temporary.get("database"),
                "temporary_still_present": temporary.get("still_present"),
                "dump_committed": backup.get("committed"),
                "host_path_recorded": backup.get("host_path"),
                "gitignored": backup.get("gitignored"),
                "source_database": backup.get("source_database"),
            }
        except json.JSONDecodeError as exc:
            ledger_error = str(exc)
    else:
        ledger_error = "尚未找到冷备证据文件；请先运行 p2_precheck_backup_restore_drill.py。"
    env_loaded = load_env_file(env_file_path())
    observed = {
        "OPENBOT_KNOWLEDGE_SDK_V2_ENABLED": parse_switch(
            os.environ.get("OPENBOT_KNOWLEDGE_SDK_V2_ENABLED") or env_loaded.get("OPENBOT_KNOWLEDGE_SDK_V2_ENABLED")
        ),
        "SPACE_FAVORITES_V7_ADAPTER_ENABLED": parse_switch(
            os.environ.get("SPACE_FAVORITES_V7_ADAPTER_ENABLED") or env_loaded.get("SPACE_FAVORITES_V7_ADAPTER_ENABLED")
        ),
        "EXPERIMENTAL_V3_ENABLED": parse_switch(
            os.environ.get("EXPERIMENTAL_V3_ENABLED") or env_loaded.get("EXPERIMENTAL_V3_ENABLED")
        ),
        "schema_v7_prod_migration_authorized": parse_switch(
            os.environ.get("SCHEMA_V7_PROD_MIGRATION_AUTHORIZED") or env_loaded.get("SCHEMA_V7_PROD_MIGRATION_AUTHORIZED")
        ),
    }
    zero_byte = (
        observed["OPENBOT_KNOWLEDGE_SDK_V2_ENABLED"] in {"false", "unset"}
        and observed["SPACE_FAVORITES_V7_ADAPTER_ENABLED"] in {"false", "unset"}
    )
    return {
        "captured_at": now_iso(),
        "console_version": CONSOLE_VERSION,
        "ledger": ledger,
        "ledger_error": ledger_error,
        "circuit_breaker": {
            "observed_process_or_env_file": observed,
            "observed_is_zero_byte_rollback": zero_byte,
            "production_required": {
                "OPENBOT_KNOWLEDGE_SDK_V2_ENABLED": False,
                "SPACE_FAVORITES_V7_ADAPTER_ENABLED": False,
                "fail_closed": True,
                "rollback_label": "双开关关闭 + fail-closed（0 字节熔断回退）",
            },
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


def _first(qs: dict, key: str, default: str = "") -> str:
    return (qs.get(key) or [default])[0]



import pharma_compliance_v12 as _pharma_v12  # noqa: E402
import nexpharma_inspector as _nexpharma  # noqa: E402


def _resolve_nexpharma_bundle(
    mode: str = "",
    space_id: str = "SPC-KRAS-G12D",
    base_url: str = "",
    bundle_path: str = "",
) -> tuple[dict, str, str | None]:
    """Load a NexPharma GxP bundle from live API, local JSON file, or builtin sample."""
    chosen_mode = (mode or "").strip().lower()
    configured_base = (base_url or "").strip().rstrip("/") or _nexpharma.nexpharma_base_url()
    if not chosen_mode:
        if bundle_path:
            chosen_mode = "file"
        elif configured_base:
            chosen_mode = "live"
        else:
            chosen_mode = "sample"

    if chosen_mode == "file":
        if not bundle_path:
            return (
                _nexpharma.build_builtin_sample_bundle(),
                "sample_fallback",
                "未提供 bundle_path，已回退到内置合规样例包。",
            )
        target = Path(bundle_path).expanduser().resolve()
        if not target.is_file() or target.suffix.lower() != ".json":
            return (
                _nexpharma.build_builtin_sample_bundle(),
                "sample_fallback",
                f"本地核查包不存在或非 .json 文件：{bundle_path}",
            )
        try:
            bundle = _nexpharma.load_gxp_bundle_file(target)
            return bundle, f"local_file:{target.name}", None
        except Exception as exc:  # noqa: BLE001
            return (
                _nexpharma.build_builtin_sample_bundle(),
                "sample_fallback",
                f"解析本地核查包失败：{exc}",
            )

    if chosen_mode == "live":
        if not configured_base:
            return (
                _nexpharma.build_builtin_sample_bundle(),
                "sample_fallback",
                "未配置 NEXPHARMA_BASE_URL，已回退到内置合规样例包。",
            )
        # Only allow loopback or configured NEXPHARMA_BASE_URL to prevent SSRF
        parsed = urlparse(configured_base)
        if configured_base != _nexpharma.nexpharma_base_url() and parsed.hostname not in {
            "127.0.0.1",
            "localhost",
            "::1",
        }:
            return (
                _nexpharma.build_builtin_sample_bundle(),
                "sample_fallback",
                "仅允许通过环境变量 NEXPHARMA_BASE_URL 或本机 loopback 地址拉取灵犀 GxP 核查包。",
            )
        try:
            bundle = _nexpharma.fetch_nexpharma_bundle(
                configured_base,
                space_id=space_id or "SPC-KRAS-G12D",
            )
            return bundle, f"live:{configured_base}", None
        except Exception as exc:  # noqa: BLE001
            return (
                _nexpharma.build_builtin_sample_bundle(),
                "sample_fallback",
                f"拉取灵犀 GxP 核查包失败（{exc}），已优雅降级至内置合规样例包。",
            )

    return _nexpharma.build_builtin_sample_bundle(), "builtin_sample", None


def view_nexpharma_audit(
    *,
    mode: str = "",
    space_id: str = "SPC-KRAS-G12D",
    role: str = "regulator_readonly",
    trace_id: str = "",
    pipeline_code: str = "",
    candidate_id: str = "",
    base_url: str = "",
    bundle_path: str = "",
) -> dict:
    bundle, source, notice = _resolve_nexpharma_bundle(
        mode=mode,
        space_id=space_id,
        base_url=base_url,
        bundle_path=bundle_path,
    )
    report = _nexpharma.build_inspection_report(
        bundle,
        inspector_role=role,
        trace_id=trace_id,
        pipeline_code=pipeline_code,
        candidate_id=candidate_id,
        source=source,
    )
    report["captured_at"] = now_iso()
    report["configured_nexpharma_base_url"] = _nexpharma.nexpharma_base_url()
    report["available_roles"] = _nexpharma.VALID_INSPECTOR_ROLES
    if notice:
        report["notice"] = notice
    return report


def _get_pharma_compliance_overview() -> dict:
    """Strictly read-only SoD compliance overview (zero DB writes, zero Staging touch)."""
    sample_spaces = [
        {
            "space_id": "pharma_bp_target_discovery",
            "stage": "target_discovery",
            "name": "靶点发现与文献调研空间 (Target Discovery)",
            "space_type": "department",
            "visibility": "team",
            "owner_department_id": "dept_pharma_target_discovery",
            "compliance_freeze": False,
        },
        {
            "space_id": "pharma_bp_preclinical",
            "stage": "preclinical",
            "name": "临床前研究空间 (Preclinical)",
            "space_type": "department",
            "visibility": "team",
            "owner_department_id": "dept_pharma_preclinical",
            "compliance_freeze": False,
        },
        {
            "space_id": "pharma_bp_cmc",
            "stage": "cmc",
            "name": "药学与工艺控制空间 (CMC)",
            "space_type": "department",
            "visibility": "team",
            "owner_department_id": "dept_pharma_cmc",
            "compliance_freeze": True,
            "frozen_reason": "CMC_GXP_BASELINE_FREEZE",
        },
        {
            "space_id": "pharma_bp_ind_nda",
            "stage": "ind_nda",
            "name": "注册申报资料空间 (IND / NDA)",
            "space_type": "department",
            "visibility": "team",
            "owner_department_id": "dept_pharma_ind_nda",
            "compliance_freeze": False,
        },
        {
            "space_id": "pharma_bp_qa_gxp",
            "stage": "qa_gxp",
            "name": "质量审计与合规归档空间 (QA / GxP)",
            "space_type": "department",
            "visibility": "team",
            "owner_department_id": "dept_pharma_qa_gxp",
            "compliance_freeze": False,
        },
    ]
    sample_events = [
        {
            "detail": {
                "trace_id": "v23-sod-sample-001",
                "request_id": "v23-sod-req-001",
                "method": "POST",
                "path": "/v2/spaces/pharma_bp_cmc/documents",
                "http_status": 403,
                "decision": "PERMISSION_DENIED",
                "reason_code": "SPACE_COMPLIANCE_FROZEN",
            }
        }
    ]
    return _pharma_v12.build_pharma_compliance_overview(sample_spaces, sample_events)


class Handler(BaseHTTPRequestHandler):
    server_version = "KnowledgeOSOpsConsole/1.1"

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

    def _audit_filters(self, qs: dict) -> dict:
        query = _first(qs, "q")
        denied_only = _first(qs, "denied_only", "0") in {"1", "true", "yes"}
        try:
            limit = int(_first(qs, "limit", "100"))
        except ValueError:
            limit = 100
        path_prefix = _first(qs, "path_prefix")
        method = _first(qs, "method")
        http_raw = _first(qs, "http_status")
        http_status = None
        if http_raw:
            try:
                http_status = int(http_raw)
            except ValueError:
                http_status = None
        category = _first(qs, "category")
        source = _first(qs, "source", "all")
        return {
            "query": query,
            "denied_only": denied_only,
            "limit": limit,
            "path_prefix": path_prefix,
            "method": method,
            "http_status": http_status,
            "category": category,
            "source": source,
        }

    def do_GET(self) -> None:  # noqa: N802

        if self.path.split('?', 1)[0] == '/api/view/pharma-compliance':

            import urllib.parse as _up

            _qs = _up.parse_qs(_up.urlparse(self.path).query)

            _fmt = (_qs.get('fmt') or [''])[0].lower()

            _overview = _get_pharma_compliance_overview()

            if _fmt == 'csv':

                _body = _pharma_v12.export_evidence_csv(_overview).encode('utf-8')

                self.send_response(200)

                self.send_header('Content-Type', 'text/csv; charset=utf-8')

                self.send_header('Content-Disposition', 'attachment; filename="pharma_compliance_evidence.csv"')

                self.send_header('Content-Length', str(len(_body)))

                self.end_headers()

                self.wfile.write(_body)

                return

            _body = _pharma_v12.export_evidence_json(_overview).encode('utf-8')

            self.send_response(200)

            self.send_header('Content-Type', 'application/json; charset=utf-8')

            if _fmt == 'json':

                self.send_header('Content-Disposition', 'attachment; filename="pharma_compliance_evidence.json"')

            self.send_header('Content-Length', str(len(_body)))

            self.end_headers()

            self.wfile.write(_body)

            return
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
                return self._json({
                    "ok": True,
                    "service": "knowledgeos-ops-console",
                    "version": CONSOLE_VERSION,
                    "captured_at": now_iso(),
                    "bind": "loopback",
                })
            if path == "/api/view/health":
                return self._json(view_health())
            if path == "/api/view/permissions":
                space_ids = qs.get("space_id") or qs.get("space_ids") or []
                return self._json(view_permissions(space_ids=space_ids))
            if path in {"/api/view/audit", "/api/view/audit/export"}:
                filters = self._audit_filters(qs)
                data = view_audit(
                    query=filters["query"],
                    denied_only=filters["denied_only"],
                    limit=filters["limit"],
                    source=filters["source"],
                    path_prefix=filters["path_prefix"],
                    method=filters["method"],
                    http_status=filters["http_status"],
                    category=filters["category"],
                )
                if path.endswith("/export"):
                    fmt = (_first(qs, "format", "json") or "json").lower()
                    source = (filters["source"] or "security").lower()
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
                            "category",
                            "permission_denied",
                            "http_status",
                        ]
                    elif source in {"audit_api", "api"}:
                        rows = data["api"].get("events") or []
                        fields = [
                            "source",
                            "event_id",
                            "tenant_id",
                            "user_id",
                            "agent_id",
                            "method",
                            "path",
                            "http_status",
                            "decision",
                            "reason_code",
                            "category",
                            "permission_denied",
                            "trace_id",
                            "run_id",
                            "plan_id",
                            "policy_generation",
                            "request_id",
                            "v21_tenant_id",
                            "v21_user_id",
                            "v21_agent_id",
                            "v21_trace_id",
                            "v21_run_id",
                            "v21_plan_id",
                            "v21_policy_generation",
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
                            "http_status",
                            "category",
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
                    export_meta = {
                        "exported_at": now_iso(),
                        "filters": data.get("filters"),
                        "query": filters["query"],
                        "denied_only": filters["denied_only"],
                        "path_prefix": filters["path_prefix"],
                        "method": filters["method"],
                        "http_status": filters["http_status"],
                        "category": filters["category"],
                        "source": source,
                    }
                    if fmt == "csv":
                        # Preserve active filters as a leading comment line plus columns.
                        header_note = "# filters=" + json.dumps(export_meta["filters"], ensure_ascii=False) + "\n"
                        payload = (header_note + to_csv(rows, fields)).encode("utf-8-sig")
                        filename = "knowledgeos-audit-{0}.csv".format(stamp)
                        return self._send(
                            200,
                            payload,
                            "text/csv; charset=utf-8",
                            {"Content-Disposition": "attachment; filename={0}".format(filename)},
                        )
                    payload = json.dumps({**export_meta, "events": rows}, ensure_ascii=False, indent=2).encode("utf-8")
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
            if path in {"/api/view/nexpharma-audit", "/api/view/nexpharma-audit/export"}:
                report = view_nexpharma_audit(
                    mode=_first(qs, "mode"),
                    space_id=_first(qs, "space_id", "SPC-KRAS-G12D"),
                    role=_first(qs, "role", "regulator_readonly"),
                    trace_id=_first(qs, "trace_id"),
                    pipeline_code=_first(qs, "pipeline_code"),
                    candidate_id=_first(qs, "candidate_id"),
                    base_url=_first(qs, "base_url"),
                    bundle_path=_first(qs, "bundle_path"),
                )
                if path.endswith("/export"):
                    fmt = (_first(qs, "format", "json") or "json").lower()
                    stamp = datetime.now(TZ).strftime("%Y%m%dT%H%M%S")
                    if fmt == "csv":
                        payload = _nexpharma.export_inspection_csv(report).encode("utf-8-sig")
                        filename = f"nexpharma-gxp-inspection-{stamp}.csv"
                        return self._send(
                            200,
                            payload,
                            "text/csv; charset=utf-8",
                            {"Content-Disposition": f"attachment; filename={filename}"},
                        )
                    payload = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
                    filename = f"nexpharma-gxp-inspection-{stamp}.json"
                    return self._send(
                        200,
                        payload,
                        "application/json; charset=utf-8",
                        {"Content-Disposition": f"attachment; filename={filename}"},
                    )
                return self._json(report)
            return self._fail(404, "NOT_FOUND")
        except Exception as exc:  # noqa: BLE001
            return self._fail(500, "内部错误：{0}".format(exc))

    def _send_static(self, name: str, content_type: str) -> None:
        path = (STATIC_DIR / name).resolve()
        if not str(path).startswith(str(STATIC_DIR.resolve())) or not path.is_file():
            return self._fail(404, "NOT_FOUND")
        self._send(200, path.read_bytes(), content_type)


def main() -> int:
    parser = argparse.ArgumentParser(description="KnowledgeOS Ops Console V1.1")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("OPS_CONSOLE_PORT", "18721")))
    args = parser.parse_args()
    if args.bind not in {"127.0.0.1", "localhost", "::1"}:
        sys.stderr.write("Refusing to bind a non-loopback address: {0}\n".format(args.bind))
        return 2
    httpd = ThreadingHTTPServer((args.bind, args.port), Handler)
    host, port = httpd.server_address[:2]
    sys.stderr.write(
        "KnowledgeOS Ops Console V1.1 listening on http://{0}:{1}/  (Asia/Shanghai {2})\n".format(host, port, now_iso())
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        sys.stderr.write("\nshutdown\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
