"""Offline unit tests for V2.3 Wave 1 Pharma 5-Space Blueprint & QA SoD Overview."""
from __future__ import annotations

import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
for p in (HERE, REPO_ROOT / "scripts", REPO_ROOT / "ops-console"):
    if p.exists() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

import pharma_blueprint_provision as bp  # noqa: E402
import pharma_compliance_v12 as qa  # noqa: E402


class _MockSpacesHandler(BaseHTTPRequestHandler):
    store: dict[str, dict] = {}

    def log_message(self, fmt: str, *args) -> None:  # pragma: no cover - silence test logs
        return

    def do_GET(self) -> None:
        if self.path == "/v2/spaces":
            body = json.dumps({"spaces": list(self.store.values())}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        if self.path == "/v2/spaces":
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            payload = json.loads(raw)
            sid = payload["space_id"]
            if sid in self.store:
                self.send_response(409)
                self.end_headers()
                return
            self.store[sid] = payload
            body = json.dumps({"space": payload}, ensure_ascii=False).encode("utf-8")
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()


class TestPharmaBlueprintProvision(unittest.TestCase):
    def setUp(self) -> None:
        _MockSpacesHandler.store = {}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _MockSpacesHandler)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def test_dry_run_and_idempotent_apply_and_verify(self) -> None:
        dry = bp.reconcile_blueprint(
            mode="dry-run",
            base_url=self.base_url,
            org_id="pharma_demo_corp",
            user_id="pharma_demo_user_researcher_lin",
        )
        self.assertEqual(dry["expected_count"], 5)
        self.assertEqual(len(dry["blueprint_sha256"]), 64)
        self.assertEqual(len(dry["report_sha256"]), 64)
        self.assertEqual(
            [s["stage"] for s in dry["spaces"]],
            ["target_discovery", "preclinical", "cmc", "ind_nda", "qa_gxp"],
        )

        rc_before = bp.main(["--verify-only", "--base-url", self.base_url])
        self.assertEqual(rc_before, 2)

        first = bp.reconcile_blueprint(
            mode="apply",
            base_url=self.base_url,
            org_id="pharma_demo_corp",
            user_id="pharma_demo_user_researcher_lin",
        )
        self.assertEqual(first["summary"]["created"], 5)
        self.assertEqual(first["summary"]["matched"], 0)

        second = bp.reconcile_blueprint(
            mode="apply",
            base_url=self.base_url,
            org_id="pharma_demo_corp",
            user_id="pharma_demo_user_researcher_lin",
        )
        self.assertEqual(second["summary"]["created"], 0)
        self.assertEqual(second["summary"]["matched"], 5)

        rc_after = bp.main(["--verify-only", "--base-url", self.base_url])
        self.assertEqual(rc_after, 0)

    def test_refuses_official_staging_and_non_loopback(self) -> None:
        for port in (18210, 18220, 55432, 16333):
            with self.assertRaises(SystemExit):
                bp.validate_base_url(f"http://127.0.0.1:{port}")
        with self.assertRaises(SystemExit):
            bp.validate_base_url("https://api.example.com")


class TestPharmaComplianceV12(unittest.TestCase):
    def test_sod_overview_and_sanitized_exports(self) -> None:
        spaces = [
            {
                "space_id": "pharma_bp_cmc",
                "stage": "cmc",
                "name": "CMC",
                "space_type": "department",
                "visibility": "team",
                "owner_department_id": "dept_pharma_cmc",
                "compliance_freeze": True,
                "frozen_reason": "IND_SUBMISSION_LOCK",
                "frozen_at": "2026-12-03T00:00:00Z",
                "token": "SECRET_SHOULD_NOT_APPEAR",
            },
            {
                "space_id": "pharma_bp_qa_gxp",
                "stage": "qa_gxp",
                "name": "QA/GxP",
                "space_type": "department",
                "visibility": "team",
                "owner_department_id": "dept_pharma_qa_gxp",
                "compliance_freeze": False,
            },
        ]
        events = [
            {
                "detail": json.dumps(
                    {
                        "trace_id": "tr-1",
                        "request_id": "req-1",
                        "method": "POST",
                        "path": "/v2/spaces/pharma_bp_cmc/documents",
                        "http_status": 403,
                        "decision": "PERMISSION_DENIED",
                        "reason_code": "SPACE_COMPLIANCE_FROZEN",
                        "authorization": "Bearer super-secret-jwt",
                    }
                )
            },
            {
                "detail": {
                    "trace_id": "tr-2",
                    "http_status": 403,
                    "decision": "PERMISSION_DENIED",
                    "reason_code": "AGENT_SPACE_CEILING",
                    "email": "alice@pharma-demo.example",
                }
            },
        ]
        overview = qa.build_pharma_compliance_overview(spaces, events, generated_at="2026-12-03T02:00:00Z")
        self.assertEqual(overview["access_mode"], "READ_ONLY_SOD")
        self.assertEqual(overview["summary"]["total_spaces"], 2)
        self.assertEqual(overview["summary"]["frozen_spaces_count"], 1)
        self.assertEqual(overview["summary"]["space_compliance_frozen_denials"], 1)
        self.assertEqual(overview["summary"]["cross_department_denials"], 1)
        self.assertEqual(len(overview["evidence_sha256"]), 64)

        json_pack = qa.export_evidence_json(overview)
        csv_pack = qa.export_evidence_csv(overview)
        for blob in (json_pack, csv_pack):
            self.assertNotIn("SECRET_SHOULD_NOT_APPEAR", blob)
            self.assertNotIn("super-secret-jwt", blob)
            self.assertNotIn("alice@pharma-demo.example", blob)
        self.assertIn("SPACE_COMPLIANCE_FROZEN", csv_pack)
        self.assertIn("AGENT_SPACE_CEILING", csv_pack)

    def test_ops_console_http_route_when_mounted(self) -> None:
        app_path = REPO_ROOT / "ops-console" / "app.py"
        if not app_path.exists():
            self.skipTest("ops-console/app.py not present in standalone scratch run")
        os.environ["OPS_CONSOLE_OFFLINE_MOCK"] = "1"
        import app as ops_app  # type: ignore  # noqa: E402

        server = ThreadingHTTPServer(("127.0.0.1", 0), ops_app.Handler)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/view/pharma-compliance", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["access_mode"], "READ_ONLY_SOD")
                self.assertEqual(data["console_version"], "1.2")

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/view/pharma-compliance?fmt=csv", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
                csv_text = resp.read().decode("utf-8")
                self.assertIn("record_type,space_id", csv_text)

            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/view/pharma-compliance", method="POST", data=b"{}")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=5)
            self.assertIn(ctx.exception.code, (404, 405, 501))
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
