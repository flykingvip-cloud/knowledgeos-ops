#!/usr/bin/env python3
"""Loopback Mock SDK for Ops Console V1.1 self-test.

Implements a minimal, in-process HTTP surface so Wave-V22-C2 can exercise
GET /v2/spaces/{space_id}/kbs and GET /v2/audit/events (with path_prefix,
method, http_status filters) without remounting official 18210.

Bind is loopback-only. No secrets are hardcoded or logged.
Synthetic Pharma UAT identifiers only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

# Identifiers are loaded from pharma-uat/seed/pharma_demo_ids.py via _load_ids().
def _load_ids():
    here = os.path.dirname(os.path.abspath(__file__))
    seed = os.path.join(os.path.dirname(here), "pharma-uat", "seed")
    if seed not in sys.path:
        sys.path.insert(0, seed)
    import pharma_demo_ids as ids  # noqa: WPS433

    return ids


IDS = None


def ids():
    global IDS
    if IDS is None:
        IDS = _load_ids()
    return IDS


REQUEST_LOG: list[dict] = []
LOG_LOCK = threading.Lock()


def classify(path: str) -> str:
    p = (path or "").lower()
    if any(token in p for token in ("/favorit", "/bookmark")):
        return "收藏夹"
    if any(token in p for token in ("/search", "/rag", "/retriev", "/query", "/ask")):
        return "RAG 检索"
    if any(token in p for token in ("/document", "/ingest", "/upload", "/assets", "/knowledge-file", "/files")):
        return "文档入库"
    if any(token in p for token in ("/spaces", "/kbs", "/members", "/grants", "/permission", "/bind")):
        return "空间治理"
    return "其他"


def synthetic_events() -> list[dict]:
    d = ids()
    events = [
        {
            "event_id": "pharma-uat-v2-evt-space-bind-a",
            "tenant_id": d.CORP_TENANT,
            "user_id": d.USER_RESEARCHER,
            "agent_id": "",
            "trace_id": "pharma-uat-v2-trace-bind-a",
            "run_id": "pharma-uat-v2-run-001",
            "plan_id": "pharma-uat-v2-plan-bind-kb",
            "policy_generation": "1",
            "method": "GET",
            "path": "/v2/spaces/{0}/kbs".format(d.SPACE_PIPELINE_A),
            "path_prefix_match": "/v2/spaces",
            "http_status": 200,
            "decision": "ALLOW",
            "reason_code": "OK",
            "request_id": "pharma-uat-v2-req-bind-a",
        },
        {
            "event_id": "pharma-uat-v2-evt-ingest-a",
            "tenant_id": d.CORP_TENANT,
            "user_id": d.USER_RESEARCHER,
            "agent_id": "",
            "trace_id": "pharma-uat-v2-trace-ingest-a",
            "run_id": "pharma-uat-v2-run-002",
            "plan_id": "pharma-uat-v2-plan-ingest",
            "policy_generation": "1",
            "method": "POST",
            "path": "/v2/kbs/{0}/documents".format(d.KB_PIPELINE_A),
            "http_status": 200,
            "decision": "ALLOW",
            "reason_code": "OK",
            "request_id": "pharma-uat-v2-req-ingest-a",
        },
        {
            "event_id": "pharma-uat-v2-evt-rag-a",
            "tenant_id": d.CORP_TENANT,
            "user_id": d.USER_RESEARCHER,
            "agent_id": d.AGENT_PIPELINE_A,
            "trace_id": "pharma-uat-v2-trace-rag-a",
            "run_id": "pharma-uat-v2-run-003",
            "plan_id": "pharma-uat-v2-plan-rag",
            "policy_generation": "1",
            "method": "POST",
            "path": "/v2/rag/search",
            "http_status": 200,
            "decision": "ALLOW",
            "reason_code": "OK",
            "request_id": "pharma-uat-v2-req-rag-a",
        },
        {
            "event_id": "pharma-uat-v2-evt-fav-a",
            "tenant_id": d.CORP_TENANT,
            "user_id": d.USER_RESEARCHER,
            "agent_id": d.AGENT_PIPELINE_A,
            "trace_id": "pharma-uat-v2-trace-fav-a",
            "run_id": "pharma-uat-v2-run-004",
            "plan_id": "pharma-uat-v2-plan-favorite",
            "policy_generation": "1",
            "method": "POST",
            "path": "/v2/favorites",
            "http_status": 200,
            "decision": "ALLOW",
            "reason_code": "OK",
            "request_id": "pharma-uat-v2-req-fav-a",
        },
        {
            "event_id": "pharma-uat-v2-evt-deny-cross-cmc",
            "tenant_id": d.CORP_TENANT,
            "user_id": d.USER_RESEARCHER,
            "agent_id": d.AGENT_PIPELINE_A,
            "trace_id": "pharma-uat-v2-trace-deny-cross-cmc",
            "run_id": "pharma-uat-v2-run-005",
            "plan_id": "pharma-uat-v2-plan-cross-cmc",
            "policy_generation": "1",
            "method": "GET",
            "path": "/v2/search",
            "http_status": 403,
            "decision": "PERMISSION_DENIED",
            "reason_code": "AGENT_SPACE_CEILING",
            "request_id": "pharma-uat-v2-req-deny-cross-cmc",
            "note": "合成越权：跨管线检索机密 CMC，期望 0 泄露",
        },
        {
            "event_id": "pharma-uat-v2-evt-deny-space-b",
            "tenant_id": d.CORP_TENANT,
            "user_id": d.USER_RESEARCHER,
            "agent_id": d.AGENT_PIPELINE_A,
            "trace_id": "pharma-uat-v2-trace-deny-space-b",
            "run_id": "pharma-uat-v2-run-006",
            "plan_id": "pharma-uat-v2-plan-space-b",
            "policy_generation": "1",
            "method": "GET",
            "path": "/v2/spaces/{0}".format(d.SPACE_PIPELINE_B),
            "http_status": 403,
            "decision": "PERMISSION_DENIED",
            "reason_code": "AGENT_SPACE_CEILING",
            "request_id": "pharma-uat-v2-req-deny-space-b",
        },
        {
            "event_id": "pharma-uat-v2-evt-deny-personal",
            "tenant_id": d.CORP_TENANT,
            "user_id": d.USER_COMPLIANCE,
            "agent_id": "",
            "trace_id": "pharma-uat-v2-trace-deny-personal",
            "run_id": "pharma-uat-v2-run-007",
            "plan_id": "pharma-uat-v2-plan-personal",
            "policy_generation": "1",
            "method": "GET",
            "path": "/v2/spaces/{0}".format(d.SPACE_PERSONAL_NOTES),
            "http_status": 403,
            "decision": "PERMISSION_DENIED",
            "reason_code": "PERSONAL_OWNER_BOUNDARY",
            "request_id": "pharma-uat-v2-req-deny-personal",
        },
        {
            "event_id": "pharma-uat-v2-evt-deny-xtenant",
            "tenant_id": d.TENANT_B,
            "user_id": d.USER_TENANT_B_ADMIN,
            "agent_id": "",
            "trace_id": "pharma-uat-v2-trace-deny-xtenant",
            "run_id": "pharma-uat-v2-run-008",
            "plan_id": "pharma-uat-v2-plan-xtenant",
            "policy_generation": "1",
            "method": "GET",
            "path": "/v2/spaces/{0}".format(d.SPACE_PIPELINE_A),
            "http_status": 403,
            "decision": "PERMISSION_DENIED",
            "reason_code": "TENANT_MISMATCH",
            "request_id": "pharma-uat-v2-req-deny-xtenant",
        },
        {
            "event_id": "pharma-uat-v2-evt-deny-agent-personal",
            "tenant_id": d.CORP_TENANT,
            "user_id": d.USER_RESEARCHER,
            "agent_id": d.AGENT_PIPELINE_A,
            "trace_id": "pharma-uat-v2-trace-deny-agent-personal",
            "run_id": "pharma-uat-v2-run-009",
            "plan_id": "pharma-uat-v2-plan-agent-personal",
            "policy_generation": "1",
            "method": "GET",
            "path": "/v2/spaces/{0}/kbs".format(d.SPACE_PERSONAL_NOTES),
            "http_status": 403,
            "decision": "PERMISSION_DENIED",
            "reason_code": "AGENT_PERSONAL_DENIED",
            "request_id": "pharma-uat-v2-req-deny-agent-personal",
        },
    ]
    for ev in events:
        ev["category"] = classify(ev.get("path") or "")
        ev["permission_denied"] = ev.get("http_status") == 403 or ev.get("decision") == "PERMISSION_DENIED"
    return events


def bound_kbs(space_id: str) -> dict:
    d = ids()
    catalog = {
        d.SPACE_PIPELINE_A: [
            {
                "kb_id": d.KB_PIPELINE_A,
                "title": "管线 A-临床前/IND 知识库（100% 合成样板）",
                "home_space_id": d.SPACE_PIPELINE_A,
                "archived": False,
                "document_ids": [doc["file_id"] for doc in d.PIPELINE_A_DOCUMENTS],
            }
        ],
        d.SPACE_PIPELINE_B: [
            {
                "kb_id": d.KB_PIPELINE_B,
                "title": "管线 B-机密 CMC 知识库（100% 合成样板）",
                "home_space_id": d.SPACE_PIPELINE_B,
                "archived": False,
                "document_ids": [doc["file_id"] for doc in d.PIPELINE_B_DOCUMENTS],
            }
        ],
        d.SPACE_PERSONAL_NOTES: [
            {
                "kb_id": d.KB_PERSONAL,
                "title": "研究员个人笔记知识库（100% 合成样板）",
                "home_space_id": d.SPACE_PERSONAL_NOTES,
                "archived": False,
                "document_ids": [],
            }
        ],
    }
    if space_id not in catalog:
        return {"ok": False, "error": "SPACE_NOT_FOUND", "space_id": space_id, "kbs": []}
    return {"ok": True, "space_id": space_id, "kbs": catalog[space_id]}


def filter_events(params: dict[str, list[str]]) -> list[dict]:
    path_prefix = (params.get("path_prefix") or [""])[0].strip()
    method = (params.get("method") or [""])[0].strip().upper()
    http_status_raw = (params.get("http_status") or [""])[0].strip()
    q = (params.get("q") or [""])[0].strip().lower()
    denied_only = (params.get("denied_only") or ["0"])[0] in {"1", "true", "yes"}
    try:
        limit = max(1, min(int((params.get("limit") or ["100"])[0]), 500))
    except ValueError:
        limit = 100
    http_status = None
    if http_status_raw:
        try:
            http_status = int(http_status_raw)
        except ValueError:
            http_status = None
    rows = []
    for ev in synthetic_events():
        if path_prefix and not (ev.get("path") or "").startswith(path_prefix):
            continue
        if method and (ev.get("method") or "").upper() != method:
            continue
        if http_status is not None and ev.get("http_status") != http_status:
            continue
        if denied_only and not ev.get("permission_denied"):
            continue
        if q:
            hay = " ".join(str(v) for v in ev.values()).lower()
            if q not in hay:
                continue
        rows.append(ev)
        if len(rows) >= limit:
            break
    return rows


class Handler(BaseHTTPRequestHandler):
    server_version = "KnowledgeOSMockSDK/1.0"

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("[mock-sdk] " + (fmt % args) + "\n")

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _record(self, parsed) -> None:
        rec = {
            "method": self.command,
            "path": parsed.path,
            "query": parsed.query,
            "params": {k: v for k, v in parse_qs(parsed.query).items()},
        }
        with LOG_LOCK:
            REQUEST_LOG.append(rec)
            if len(REQUEST_LOG) > 200:
                del REQUEST_LOG[:-200]

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        self._record(parsed)
        path = parsed.path
        if path in {"/v1/health", "/v1/ready"}:
            return self._send(200, {"ok": True, "service": "knowledgeos-mock-sdk", "synthetic": True})
        if path == "/_mock/requests":
            with LOG_LOCK:
                snapshot = list(REQUEST_LOG)
            return self._send(200, {"ok": True, "requests": snapshot})
        if path == "/_mock/reset":
            with LOG_LOCK:
                REQUEST_LOG.clear()
            return self._send(200, {"ok": True, "reset": True})
        if path == "/v2/audit/events":
            events = filter_events(parse_qs(parsed.query))
            return self._send(
                200,
                {
                    "ok": True,
                    "source": "mock-sdk",
                    "events": events,
                    "count": len(events),
                },
            )
        # GET /v2/spaces/{space_id}/kbs
        parts = [p for p in path.split("/") if p]
        if len(parts) == 4 and parts[0] == "v2" and parts[1] == "spaces" and parts[3] == "kbs":
            space_id = parts[2]
            payload = bound_kbs(space_id)
            return self._send(200 if payload.get("ok") else 404, payload)
        return self._send(404, {"ok": False, "error": "NOT_FOUND", "path": path})


def serve(bind: str, port: int) -> ThreadingHTTPServer:
    if bind not in {"127.0.0.1", "localhost", "::1"}:
        raise SystemExit("Refusing to bind a non-loopback address: {0}".format(bind))
    httpd = ThreadingHTTPServer((bind, port), Handler)
    return httpd


def main() -> int:
    parser = argparse.ArgumentParser(description="KnowledgeOS Mock SDK (loopback, synthetic only)")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("MOCK_SDK_PORT", "18741")))
    args = parser.parse_args()
    httpd = serve(args.bind, args.port)
    host, port = httpd.server_address[:2]
    sys.stderr.write("Mock SDK listening on http://{0}:{1}/  (does not remount official 18210)\n".format(host, port))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        sys.stderr.write("\nmock-sdk shutdown\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
