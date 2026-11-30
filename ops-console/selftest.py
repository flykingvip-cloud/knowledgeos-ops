#!/usr/bin/env python3
"""Self-test for KnowledgeOS Ops Console V1.1.

Covers (a) offline degrade and (b) online Mock SDK bidirectional integration.
Also runs the Pharma UAT V2 SQLite rehearsal and writes both logs for the hand-in.
Does not remount official 18210 and does not write official Staging.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EVIDENCE = ROOT / "runbooks" / "p2-precheck" / "evidence"
LOG_PATH = EVIDENCE / "WAVE_V22_C2_OPS_CONSOLE_SELFTEST.log"
SQLITE_LOG_PATH = EVIDENCE / "WAVE_V22_C2_SQLITE_REHEARSAL.log"
SQLITE_DB = ROOT / "staging" / ".local" / "pharma-uat" / "pharma_uat_v2_rehearsal.sqlite"
FREEZE_SHA = "f168c0d2c95f2655912b75833076954a94ccc5890f969a1254cb4a7fb225f404"
SDK_PIN = "28cd6473ec241c14a4d0993116164555b60b4ced"
VP_PIN = "dace9fd9e45dd74360ec2fe5889bcc13e2b2fc0b"
BACKUP_SHA = "b7f3aed4dd0453ca4009e7a810b85afe1bdba152401fac60004b943051c6dccb"
MOCK_PORT = 18741
CONSOLE_OFFLINE_PORT = 18731
CONSOLE_ONLINE_PORT = 18732
SPACE_A = "pharma_demo_space_pipeline_a_ind"
SPACE_B = "pharma_demo_space_pipeline_b_cmc"
KB_A = "pharma_demo_kb_pipeline_a_ind"
KB_B = "pharma_demo_kb_pipeline_b_cmc"


def stamp() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S %Z")


class Log:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.failures = 0

    def write(self, line: str) -> None:
        text = "[{0}] {1}".format(stamp(), line)
        self.lines.append(text)
        print(text)

    def check(self, name: str, cond: bool, detail: str = "") -> None:
        if cond:
            self.write("PASS  {0}  {1}".format(name, detail).rstrip())
        else:
            self.failures += 1
            self.write("FAIL  {0}  {1}".format(name, detail).rstrip())

    def flush(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")


def get(url: str, timeout: float = 20):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        body = resp.read()
        return resp.status, resp.headers, body


def start_proc(args: list[str], env: dict, cwd: Path) -> subprocess.Popen:
    return subprocess.Popen(
        args,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def wait_http(url: str, predicate, attempts: int = 50) -> tuple[bool, str]:
    last = ""
    for _ in range(attempts):
        try:
            status, _, body = get(url, timeout=2)
            if predicate(status, body):
                return True, ""
            last = "http={0} body={1}".format(status, body[:200])
        except Exception as exc:  # noqa: BLE001
            last = str(exc)
            time.sleep(0.1)
    return False, last


def stop_proc(proc: subprocess.Popen | None) -> str:
    if proc is None:
        return ""
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
    try:
        err = proc.stderr.read() if proc.stderr else ""
    except Exception:
        err = ""
    safe = []
    for line in (err or "").splitlines()[-12:]:
        if "PASSWORD" in line.upper() or "token=" in line.lower() or "Bearer " in line:
            continue
        safe.append(line)
    return "\n".join(safe)


def secret_scan(log: Log) -> None:
    assign_pat = re.compile(r"(?i)\b(password|passwd|secret|api_key|access_token)\s*=\s*['\"]([^'\"]+)['\"]")
    hits = []
    for path in [HERE / "app.py", HERE / "policy.py", HERE / "selftest.py", HERE / "start.sh", HERE / "mock_sdk.py"]:
        if not path.is_file():
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "password=" in line and ("in " in line or "token" in line or "compile(" in line or "leaking" in line):
                continue
            m = assign_pat.search(line)
            if not m:
                continue
            value = m.group(2)
            if value.startswith("(?i)") or "\\s*" in value or value in {"password=", "PASSWORD="}:
                continue
            hits.append("{0}:{1}".format(path.name, lineno))
    log.check("zero_hardcoded_secrets_in_console_source", not hits, "hits=" + ",".join(hits))


def run_sqlite_rehearsal(log: Log) -> None:
    loader = ROOT / "pharma-uat" / "seed" / "load_pharma_demo_fixtures.py"
    # Official staging anti-write guards (must not connect).
    for args, expect in [
        ([sys.executable, str(loader), "--apply", "--pghost", "127.0.0.1", "--pgport", "55432", "--pgdatabase", "knowledgeos_v21_staging"], "Refusing"),
        ([sys.executable, str(loader), "--apply", "--pghost", "127.0.0.1", "--pgport", "55432", "--pgdatabase", "anything_else"], "Refusing"),
        ([sys.executable, str(loader), "--apply", "--pghost", "localhost", "--pgport", "55432", "--pgdatabase", "demo"], "Refusing"),
        ([sys.executable, str(loader), "--apply", "--pgdatabase", "knowledgeos_v21_staging"], "Refusing"),
    ]:
        proc = subprocess.run(args, cwd=str(loader.parent), text=True, capture_output=True)
        blob = (proc.stdout or "") + (proc.stderr or "")
        log.check(
            "pharma_guard_" + args[-1].replace("/", "_"),
            proc.returncode != 0 and "Refusing" in blob,
            "exit={0}".format(proc.returncode),
        )

    SQLITE_DB.parent.mkdir(parents=True, exist_ok=True)
    if SQLITE_DB.exists():
        SQLITE_DB.unlink()
    proc = subprocess.run(
        [
            sys.executable,
            str(loader),
            "--sqlite",
            str(SQLITE_DB),
            "--rehearsal-log",
            str(SQLITE_LOG_PATH),
        ],
        cwd=str(loader.parent),
        text=True,
        capture_output=True,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    log.check("sqlite_rehearsal_exit0", proc.returncode == 0, out[-400:])
    summary = {}
    try:
        start = out.find("{")
        end = out.rfind("}")
        if start >= 0 and end > start:
            summary = json.loads(out[start : end + 1])
    except json.JSONDecodeError:
        summary = {}
    log.check("sqlite_docs_pipeline_a_eq_2", summary.get("documents_pipeline_a") == 2, json.dumps(summary, ensure_ascii=False))
    log.check("sqlite_docs_pipeline_b_eq_2", summary.get("documents_pipeline_b") == 2, str(summary.get("documents_pipeline_b")))
    log.check("sqlite_marker_count_eq_4", summary.get("synthetic_marker_present") == 4, str(summary.get("synthetic_marker_present")))
    log.check("sqlite_rehearsal_log_written", SQLITE_LOG_PATH.is_file(), str(SQLITE_LOG_PATH))
    if SQLITE_LOG_PATH.is_file():
        text = SQLITE_LOG_PATH.read_text(encoding="utf-8")
        log.check("sqlite_log_mentions_official_untouched", "official_staging_untouched=true" in text)
        leaked = any(token in text for token in ("password=", "PASSWORD=", "postgres://", "postgresql://"))
        log.check("sqlite_log_no_secrets", not leaked)
    log.write("sqlite_rehearsal_db_gitignored_path=" + str(SQLITE_DB) + " (must remain untracked)")


def freeze_checks(log: Log) -> None:
    freeze = ROOT / "pinned-releases" / "v2.1-freeze.json"
    digest = __import__("hashlib").sha256(freeze.read_bytes()).hexdigest()
    data = json.loads(freeze.read_text(encoding="utf-8"))
    log.check("freeze_sha256_unchanged", digest == FREEZE_SHA, digest)
    log.check("freeze_sdk_pin", data["anchors"]["knowledge-sdk"]["commit"] == SDK_PIN, data["anchors"]["knowledge-sdk"]["commit"])
    log.check("freeze_openbot_pin", data["anchors"]["openbot-vp"]["commit"] == VP_PIN, data["anchors"]["openbot-vp"]["commit"])


def common_view_checks(log: Log, base: str, prefix: str) -> dict:
    status, _, body = get(base + "/")
    log.check(prefix + "ui_index_ok", status == 200 and "KnowledgeOS Ops 控制台" in body.decode("utf-8", "replace") and "V1.1" in body.decode("utf-8", "replace"), "http=" + str(status))
    health = json.loads(get(base + "/api/view/health")[2])
    log.check(prefix + "view1_freeze_triple_present", bool(health.get("freeze", {}).get("triple", {}).get("knowledge_sdk")))
    log.check(prefix + "view1_freeze_sha_matches", health.get("freeze", {}).get("sha256") == FREEZE_SHA)
    blob = json.dumps(health)
    leaked = any(token in blob for token in ("password=", "PASSWORD=", "postgres://", "postgresql://"))
    log.check(prefix + "view1_credentials_values_not_leaked", not leaked)
    log.write(prefix + "view1_degraded=" + ",".join(health.get("degraded") or []) + " postgres_healthy=" + str(health.get("all_core_data_plane_healthy")))
    if "postgres" not in (health.get("degraded") or []) and "qdrant" not in (health.get("degraded") or []):
        log.check(prefix + "view1_core_data_plane_healthy", True)
    else:
        log.check(prefix + "view1_core_data_plane_healthy", False, str(health.get("degraded")))
    sdk = health.get("probes", {}).get("sdk_18210_health", {})
    log.write(prefix + "view1_official_18210_health_http=" + str(sdk.get("http_code")) + " ok=" + str(sdk.get("ok")))
    perm = json.loads(get(base + "/api/view/permissions")[2])
    log.check(prefix + "view2_official_t08_is_eight_actions", perm.get("official_t08", {}).get("official_en") == "Eight independent action grants")
    log.check(prefix + "view2_matrix_present", len(perm.get("personal_space_isolation_matrix") or []) >= 4)
    log.check(prefix + "view2_actions_count_8", len(perm.get("official_actions") or []) == 8)
    if perm.get("live_inventory", {}).get("ok"):
        log.check(prefix + "view2_live_inventory_ok", True, "counts=" + json.dumps(perm["live_inventory"]["counts"], ensure_ascii=False))
    else:
        log.check(prefix + "view2_live_inventory_ok", False, str(perm.get("live_inventory")))
    backup = json.loads(get(base + "/api/view/backup")[2])
    ledger = backup.get("ledger") or {}
    log.check(prefix + "view4_ledger_present", backup.get("ledger_error") is None and bool(ledger.get("backup_sha256")))
    log.check(prefix + "view4_backup_sha_matches_drill", ledger.get("backup_sha256") == BACKUP_SHA, str(ledger.get("backup_sha256")))
    log.check(prefix + "view4_rto_present", ledger.get("rto_seconds") is not None, str(ledger.get("rto_seconds")))
    log.check(prefix + "view4_four_states", len((backup.get("circuit_breaker") or {}).get("four_states") or []) == 4)
    log.check(prefix + "view4_fail_closed", bool((backup.get("circuit_breaker") or {}).get("fail_closed")))
    return {"health": health, "perm": perm, "backup": backup}


def phase_offline(log: Log) -> None:
    log.write("=== PHASE A: offline degrade (no Mock SDK, official 18210 not remounted) ===")
    env = os.environ.copy()
    env["KNOWLEDGEOS_OPS_ROOT"] = str(ROOT)
    # Point governance API at a closed loopback port so the test does not wait on official 18210, and does not start it.
    env["KNOWLEDGEOS_SDK_BASE_URL"] = "http://127.0.0.1:18740"
    env["KNOWLEDGEOS_CONSOLE_SPACE_IDS"] = "{0},{1}".format(SPACE_A, SPACE_B)
    env.pop("KNOWLEDGEOS_SDK_TOKEN", None)
    proc = start_proc([sys.executable, str(HERE / "app.py"), "--bind", "127.0.0.1", "--port", str(CONSOLE_OFFLINE_PORT)], env, HERE)
    try:
        base = "http://127.0.0.1:{0}".format(CONSOLE_OFFLINE_PORT)
        ok, err = wait_http(base + "/api/health", lambda s, b: s == 200 and json.loads(b).get("ok") is True)
        log.check("offline_console_loopback_health", ok, err if not ok else base)
        if not ok:
            return
        common_view_checks(log, base, "offline_")
        perm = json.loads(get(base + "/api/view/permissions?space_id={0}&space_id={1}".format(SPACE_A, SPACE_B))[2])
        bound = perm.get("bound_kbs") or {}
        log.check("offline_view2_bound_kbs_degraded", bound.get("degraded") is True or bound.get("ok") is False, json.dumps({k: bound.get(k) for k in ("ok", "degraded", "reason")}, ensure_ascii=False))
        log.check("offline_view2_policy_still_visible", bool(perm.get("title_mapping_note")) and len(perm.get("layers") or []) == 5)
        audit = json.loads(get(base + "/api/view/audit?limit=20")[2])
        log.check("offline_view3_seven_keys", len(audit.get("seven_keys") or []) == 7)
        log.check("offline_view3_api_degraded", not (audit.get("api") or {}).get("ok"), "http=" + str((audit.get("api") or {}).get("http_code")))
        log.check("offline_view3_security_source_ok", bool(audit.get("ks_v7_security_event", {}).get("ok")))
        # Filters still apply on the fallback table.
        filtered = json.loads(get(base + "/api/view/audit?path_prefix=/v2/spaces&method=GET&http_status=403&limit=50")[2])
        evs = (filtered.get("ks_v7_security_event") or {}).get("events") or []
        ok_filter = all((e.get("path") or "").startswith("/v2/spaces") and (e.get("method") or "").upper() == "GET" for e in evs)
        # http_status may be present on V2 traces; allow empty pages if official table has no matching synthetic rows.
        log.check("offline_view3_fallback_filters_applied", ok_filter, "rows=" + str(len(evs)))
        status, headers, body = get(base + "/api/view/audit/export?format=csv&source=security&path_prefix=/v2/spaces&method=GET&http_status=403&limit=5")
        text = body.decode("utf-8-sig", "replace")
        log.check("offline_view3_csv_export_preserves_filters", status == 200 and "csv" in headers.get("Content-Type", "") and "path_prefix" in text and "/v2/spaces" in text, headers.get("Content-Type", ""))
        status, headers, body = get(base + "/api/view/audit/export?format=json&source=security&denied_only=1&path_prefix=/v2&limit=5")
        payload = json.loads(body)
        log.check(
            "offline_view3_json_export_preserves_filters",
            status == 200 and payload.get("filters", {}).get("path_prefix") == "/v2" and payload.get("denied_only") is True,
            json.dumps(payload.get("filters"), ensure_ascii=False),
        )
    finally:
        err = stop_proc(proc)
        for line in err.splitlines():
            log.write("offline_server: " + line)


def phase_online(log: Log) -> None:
    log.write("=== PHASE B: online Mock SDK bidirectional integration ===")
    env_mock = os.environ.copy()
    env_mock["KNOWLEDGEOS_OPS_ROOT"] = str(ROOT)
    mock = start_proc([sys.executable, str(HERE / "mock_sdk.py"), "--bind", "127.0.0.1", "--port", str(MOCK_PORT)], env_mock, HERE)
    env = os.environ.copy()
    env["KNOWLEDGEOS_OPS_ROOT"] = str(ROOT)
    env["KNOWLEDGEOS_SDK_BASE_URL"] = "http://127.0.0.1:{0}".format(MOCK_PORT)
    env["KNOWLEDGEOS_CONSOLE_SPACE_IDS"] = "{0},{1}".format(SPACE_A, SPACE_B)
    env.pop("KNOWLEDGEOS_SDK_TOKEN", None)
    console = start_proc([sys.executable, str(HERE / "app.py"), "--bind", "127.0.0.1", "--port", str(CONSOLE_ONLINE_PORT)], env, HERE)
    try:
        mock_base = "http://127.0.0.1:{0}".format(MOCK_PORT)
        ok, err = wait_http(mock_base + "/v1/health", lambda s, b: s == 200 and json.loads(b).get("ok") is True)
        log.check("mock_sdk_health", ok, err if not ok else mock_base)
        # Reset mock request log after health wait.
        get(mock_base + "/_mock/reset")
        base = "http://127.0.0.1:{0}".format(CONSOLE_ONLINE_PORT)
        ok, err = wait_http(base + "/api/health", lambda s, b: s == 200 and json.loads(b).get("version") == "1.1")
        log.check("online_console_loopback_health", ok, err if not ok else base)
        if not ok:
            return
        common_view_checks(log, base, "online_")
        perm = json.loads(get(base + "/api/view/permissions?space_id={0}&space_id={1}".format(SPACE_A, SPACE_B))[2])
        bound = perm.get("bound_kbs") or {}
        log.check("online_view2_bound_kbs_ok", bound.get("ok") is True, json.dumps({k: bound.get(k) for k in ("ok", "degraded", "reason")}, ensure_ascii=False))
        kbs_by_space = {row["space_id"]: [kb.get("kb_id") for kb in (row.get("kbs") or [])] for row in bound.get("spaces") or []}
        log.check("online_view2_space_a_kb", KB_A in (kbs_by_space.get(SPACE_A) or []), json.dumps(kbs_by_space, ensure_ascii=False))
        log.check("online_view2_space_b_kb", KB_B in (kbs_by_space.get(SPACE_B) or []), json.dumps(kbs_by_space.get(SPACE_B), ensure_ascii=False))

        # Bidirectional: console -> mock /v2/spaces/.../kbs was received.
        mock_log = json.loads(get(mock_base + "/_mock/requests")[2])
        kb_paths = [r.get("path") for r in mock_log.get("requests") or []]
        log.check(
            "online_view2_mock_received_space_kbs",
            "/v2/spaces/{0}/kbs".format(SPACE_A) in kb_paths and "/v2/spaces/{0}/kbs".format(SPACE_B) in kb_paths,
            json.dumps(kb_paths, ensure_ascii=False),
        )

        get(mock_base + "/_mock/reset")
        filt = "path_prefix={0}&method=GET&http_status=403&limit=50".format(urllib.parse.quote("/v2/search", safe=""))
        audit = json.loads(get(base + "/api/view/audit?" + filt)[2])
        log.check("online_view3_api_ok", bool((audit.get("api") or {}).get("ok")), "http=" + str((audit.get("api") or {}).get("http_code")))
        api_events = (audit.get("api") or {}).get("events") or []
        log.check("online_view3_filter_rows_nonempty", len(api_events) >= 1, "rows=" + str(len(api_events)))
        log.check(
            "online_view3_filter_match",
            all(
                (e.get("path") or "").startswith("/v2/search")
                and (e.get("method") or "").upper() == "GET"
                and e.get("http_status") == 403
                and e.get("permission_denied")
                for e in api_events
            ),
            json.dumps([{k: e.get(k) for k in ("path", "method", "http_status", "decision", "trace_id")} for e in api_events], ensure_ascii=False),
        )
        # Bidirectional: mock received the same filters.
        mock_log = json.loads(get(mock_base + "/_mock/requests")[2])
        audit_reqs = [r for r in mock_log.get("requests") or [] if r.get("path") == "/v2/audit/events"]
        sent = (audit_reqs[-1].get("params") if audit_reqs else {}) or {}
        # parse_qs values are lists
        def first(params, key):
            val = params.get(key)
            if isinstance(val, list):
                return val[0] if val else ""
            return val or ""
        log.check(
            "online_view3_mock_received_filters",
            first(sent, "path_prefix") == "/v2/search" and first(sent, "method") == "GET" and first(sent, "http_status") == "403",
            json.dumps(sent, ensure_ascii=False),
        )

        all_events = json.loads(get(base + "/api/view/audit?limit=50")[2])
        classified = all_events.get("classified") or {}
        for name in ("空间治理", "文档入库", "RAG 检索", "收藏夹"):
            log.check("online_view3_category_" + name, len(classified.get(name) or []) >= 1, "n=" + str(len(classified.get(name) or [])))
        denied = [e for e in ((all_events.get("api") or {}).get("events") or []) if e.get("permission_denied")]
        log.check("online_view3_denied_flagged", len(denied) >= 3, "denied=" + str(len(denied)))

        status, headers, body = get(base + "/api/view/audit/export?format=json&source=audit_api&" + filt)
        payload = json.loads(body)
        log.check(
            "online_view3_json_export_preserves_filters",
            status == 200
            and payload.get("filters", {}).get("path_prefix") == "/v2/search"
            and payload.get("filters", {}).get("method") == "GET"
            and payload.get("filters", {}).get("http_status") == 403
            and all(e.get("http_status") == 403 for e in payload.get("events") or []),
            json.dumps(payload.get("filters"), ensure_ascii=False),
        )
        status, headers, body = get(base + "/api/view/audit/export?format=csv&source=audit_api&" + filt)
        text = body.decode("utf-8-sig", "replace")
        log.check("online_view3_csv_export_preserves_filters", status == 200 and "path_prefix" in text and "/v2/search" in text and "403" in text)
    finally:
        err_c = stop_proc(console)
        err_m = stop_proc(mock)
        for line in err_c.splitlines():
            log.write("online_server: " + line)
        for line in err_m.splitlines():
            log.write("mock_server: " + line)


def main() -> int:
    log = Log()
    log.write("KnowledgeOS Ops Console V1.1 self-test starting")
    log.write("repo=" + str(ROOT))
    os.environ["KNOWLEDGEOS_OPS_ROOT"] = str(ROOT)
    secret_scan(log)
    freeze_checks(log)
    run_sqlite_rehearsal(log)
    try:
        phase_offline(log)
        phase_online(log)
    finally:
        log.write("self-test finished failures=" + str(log.failures))
        log.flush(LOG_PATH)
        log.write("wrote " + str(LOG_PATH))
        log.flush(LOG_PATH)
    return 1 if log.failures else 0


if __name__ == "__main__":
    sys.exit(main())
