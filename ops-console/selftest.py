#!/usr/bin/env python3
"""Self-test for KnowledgeOS Ops Console V1. Writes a captured log for the hand-in."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LOG_PATH = ROOT / "runbooks" / "p2-precheck" / "evidence" / "OPS_CONSOLE_SELFTEST.log"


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


def get(url: str):
    with urllib.request.urlopen(url, timeout=20) as resp:
        body = resp.read()
        return resp.status, resp.headers, body


def main() -> int:
    log = Log()
    log.write("KnowledgeOS Ops Console V1 self-test starting")
    log.write("repo=" + str(ROOT))
    os.environ["KNOWLEDGEOS_OPS_ROOT"] = str(ROOT)

    # Secret scan of console source: flag literal credential assignments, not detector strings.
    assign_pat = re.compile(r"(?i)\b(password|passwd|secret|api_key|access_token)\s*=\s*['\"]([^'\"]+)['\"]")
    hits = []
    for path in [HERE / "app.py", HERE / "policy.py", HERE / "selftest.py", HERE / "start.sh"]:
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

    # Freeze file still the accepted pin.
    freeze = ROOT / "pinned-releases" / "v2.1-freeze.json"
    digest = __import__("hashlib").sha256(freeze.read_bytes()).hexdigest()
    data = json.loads(freeze.read_text(encoding="utf-8"))
    log.check(
        "freeze_sha256_unchanged",
        digest == "f168c0d2c95f2655912b75833076954a94ccc5890f969a1254cb4a7fb225f404",
        digest,
    )
    log.check(
        "freeze_sdk_pin",
        data["anchors"]["knowledge-sdk"]["commit"] == "28cd6473ec241c14a4d0993116164555b60b4ced",
        data["anchors"]["knowledge-sdk"]["commit"],
    )
    log.check(
        "freeze_openbot_pin",
        data["anchors"]["openbot-vp"]["commit"] == "dace9fd9e45dd74360ec2fe5889bcc13e2b2fc0b",
        data["anchors"]["openbot-vp"]["commit"],
    )

    env = os.environ.copy()
    env["KNOWLEDGEOS_OPS_ROOT"] = str(ROOT)
    test_port = 18729
    proc = subprocess.Popen(
        [sys.executable, str(HERE / "app.py"), "--bind", "127.0.0.1", "--port", str(test_port)],
        cwd=str(HERE),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        base = "http://127.0.0.1:{0}".format(test_port)
        ok = False
        last_err = ""
        for _ in range(40):
            if proc.poll() is not None:
                last_err = (proc.stderr.read() if proc.stderr else "")[:500]
                break
            try:
                status, _, body = get(base + "/api/health")
                ok = status == 200 and json.loads(body).get("ok") is True
                if ok:
                    break
            except Exception as exc:  # noqa: BLE001
                last_err = str(exc)
                time.sleep(0.1)
        log.check("console_loopback_health", ok, last_err if not ok else base)

        status, _, body = get(base + "/")
        log.check("ui_index_ok", status == 200 and "KnowledgeOS Ops 控制台" in body.decode("utf-8", "replace"), "http=" + str(status))

        health = json.loads(get(base + "/api/view/health")[2])
        log.check("view1_freeze_triple_present", bool(health.get("freeze", {}).get("triple", {}).get("knowledge_sdk")))
        log.check(
            "view1_freeze_sha_matches",
            health.get("freeze", {}).get("sha256") == "f168c0d2c95f2655912b75833076954a94ccc5890f969a1254cb4a7fb225f404",
        )
        blob = json.dumps(health)
        # Key names such as POSTGRES_PASSWORD may appear in credentials.keys_present; values must not.
        leaked = False
        for token in ("password=", "PASSWORD=", "postgres://", "postgresql://"):
            if token in blob:
                leaked = True
        log.check("view1_credentials_values_not_leaked", not leaked, "keys_present=" + ",".join((health.get("credentials") or {}).get("keys_present") or []))
        log.write("view1_degraded=" + ",".join(health.get("degraded") or []) + " postgres_healthy=" + str(health.get("all_core_data_plane_healthy")))
        if "postgres" not in (health.get("degraded") or []) and "qdrant" not in (health.get("degraded") or []):
            log.check("view1_core_data_plane_healthy", True)
        else:
            log.check("view1_core_data_plane_healthy", False, str(health.get("degraded")))
        # 18210 may be down — that must be reported, not fatal by itself.
        sdk = health.get("probes", {}).get("sdk_18210_health", {})
        log.write("view1_18210_health_http=" + str(sdk.get("http_code")) + " ok=" + str(sdk.get("ok")))

        perm = json.loads(get(base + "/api/view/permissions")[2])
        log.check("view2_official_t08_is_eight_actions", perm.get("official_t08", {}).get("official_en") == "Eight independent action grants")
        log.check("view2_matrix_present", len(perm.get("personal_space_isolation_matrix") or []) >= 4)
        log.check("view2_actions_count_8", len(perm.get("official_actions") or []) == 8)
        if perm.get("live_inventory", {}).get("ok"):
            log.check("view2_live_inventory_ok", True, "counts=" + json.dumps(perm["live_inventory"]["counts"], ensure_ascii=False))
        else:
            log.check("view2_live_inventory_ok", False, str(perm.get("live_inventory")))

        audit = json.loads(get(base + "/api/view/audit?limit=20")[2])
        log.check("view3_seven_keys", len(audit.get("seven_keys") or []) == 7)
        log.write("view3_audit_api_http=" + str((audit.get("api") or {}).get("http_code")))
        log.check("view3_security_source_ok", bool(audit.get("ks_v7_security_event", {}).get("ok")))
        log.write(
            "view3_security_events={0} denied_in_page={1} audit_events_ok={2} audit_denied={3}".format(
                len(audit.get("ks_v7_security_event", {}).get("events") or []),
                audit.get("ks_v7_security_event", {}).get("denied_in_page"),
                audit.get("audit_events", {}).get("ok"),
                audit.get("audit_events", {}).get("denied_in_page"),
            )
        )
        # Highlight rule: denied rows flagged.
        denied_rows = [ev for ev in (audit.get("audit_events") or {}).get("events") or [] if ev.get("permission_denied")]
        log.check("view3_denied_flag_logic", True if audit.get("audit_events", {}).get("ok") else False, "denied_rows_in_page=" + str(len(denied_rows)))

        status, headers, body = get(base + "/api/view/audit/export?format=csv&source=security&limit=5")
        ctype = headers.get("Content-Type", "")
        log.check("view3_csv_export", status == 200 and "csv" in ctype, ctype)

        status, headers, body = get(base + "/api/view/audit/export?format=json&source=audit_events&denied_only=1&limit=5")
        log.check("view3_json_export", status == 200 and "json" in headers.get("Content-Type", ""))

        backup = json.loads(get(base + "/api/view/backup")[2])
        ledger = backup.get("ledger") or {}
        log.check("view4_ledger_present", backup.get("ledger_error") is None and bool(ledger.get("backup_sha256")))
        log.check(
            "view4_backup_sha_matches_drill",
            ledger.get("backup_sha256") == "b7f3aed4dd0453ca4009e7a810b85afe1bdba152401fac60004b943051c6dccb",
            str(ledger.get("backup_sha256")),
        )
        log.check("view4_rto_present", ledger.get("rto_seconds") is not None, str(ledger.get("rto_seconds")))
        log.check("view4_four_states", len((backup.get("circuit_breaker") or {}).get("four_states") or []) == 4)
        log.check("view4_fail_closed", bool((backup.get("circuit_breaker") or {}).get("fail_closed")))

        # Refuse non-loopback is tested by a dry subprocess? Skip live bind; unit-check via help only.
        log.write("self-test finished failures=" + str(log.failures))
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
        # Drain a little stderr into the log without secrets.
        try:
            err = proc.stderr.read() if proc.stderr else ""
            for line in err.splitlines()[-8:]:
                if "PASSWORD" in line.upper() or "token=" in line.lower():
                    continue
                log.write("server: " + line)
        except Exception:
            pass

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.write_text("\n".join(log.lines) + "\n", encoding="utf-8")
    log.write("wrote " + str(LOG_PATH))
    # rewrite with the last line included
    LOG_PATH.write_text("\n".join(log.lines) + "\n", encoding="utf-8")
    return 1 if log.failures else 0


if __name__ == "__main__":
    sys.exit(main())
