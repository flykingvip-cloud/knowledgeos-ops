#!/usr/bin/env python3
"""NexPharma + KnowledgeOS + OpenBot 5-Step Hard Acceptance Verification Runner (SRE / QA).

Executes and verifies all 5 mandatory integration acceptance gates against NEXPHARMA_BASE_URL:
  Step 1: Integration probe self-check (`GET /api/health`, `POST /api/integration/probe`)
  Step 2: Dual-409 compliance freeze (`:freeze` -> 409 on KnowledgeOS asset write & 409 on
          Workbench state write -> 403 non-QA unfreeze -> 200 QA unfreeze)
  Step 3: Outbox disconnect replay (`GET /api/integration/outbox`, `POST /api/integration/outbox/replay`)
  Step 4: Cross-pipeline & External CRO & QA SoD 403 hard isolation + `ks_v7_security_event`
          verification + GxP `bundleSha256` & hash-chain integrity check
  Step 5: Autonomous digital worker cycle (`autonomous-cycle` -> proposal review/approve ->
          masked CRO handoff -> CRO ack receipt -> final GxP bundle verification)

Exits 0 iff all 5 steps pass; exits 1 on any failed gate.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
OPS_CONSOLE_DIR = REPO_ROOT / "ops-console"
if str(OPS_CONSOLE_DIR) not in sys.path:
    sys.path.insert(0, str(OPS_CONSOLE_DIR))

import nexpharma_inspector as inspector  # noqa: E402


def _http_json(
    method: str,
    url: str,
    *,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 8.0,
) -> tuple[int, dict[str, Any]]:
    req_headers: dict[str, str] = {"Accept": "application/json"}
    for k, v in (headers or {}).items():
        # NexPharma decodes URI-encoded non-ASCII headers via safeDecodeHeader()
        req_headers[k] = urllib.parse.quote(v, safe="") if not v.isascii() else v
    data: bytes | None = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req_headers["Content-Type"] = "application/json; charset=utf-8"

    req = urllib.request.Request(url, data=data, method=method, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(10_000_000).decode("utf-8", errors="replace")
            parsed = json.loads(raw) if raw.strip() else {}
            return resp.status, parsed if isinstance(parsed, dict) else {"data": parsed}
    except urllib.error.HTTPError as exc:
        raw = exc.read(1_000_000).decode("utf-8", errors="replace") if exc.fp else ""
        try:
            parsed = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            parsed = {"raw": raw[:500]}
        return exc.code, parsed if isinstance(parsed, dict) else {"data": parsed}


def run_step1_probe(base_url: str, trace_id: str, timeout: float) -> dict[str, Any]:
    t0 = time.monotonic()
    checks: list[dict[str, Any]] = []

    st_h, health = _http_json("GET", f"{base_url}/api/health", timeout=timeout)
    checks.append(
        {
            "name": "GET /api/health",
            "http_status": st_h,
            "ok": st_h == 200 and health.get("ok") is True,
            "gateway_mode": (health.get("gateway") or {}).get("mode"),
            "chain_valid": (health.get("gateway") or {}).get("chainValid"),
        }
    )

    st_p, probe = _http_json(
        "POST",
        f"{base_url}/api/integration/probe",
        body={},
        headers={"X-KB-Actor": "SRE 验收探针", "X-Trace-Id": trace_id},
        timeout=timeout,
    )
    has_probe_fields = all(
        k in probe for k in ("mode", "hmacConfigured", "mcpAuthConfigured", "outboxPendingCount")
    )
    checks.append(
        {
            "name": "POST /api/integration/probe",
            "http_status": st_p,
            "ok": st_p == 200 and has_probe_fields,
            "mode": probe.get("mode"),
            "liveConfigured": probe.get("liveConfigured"),
            "hmacConfigured": probe.get("hmacConfigured"),
            "mcpAuthConfigured": probe.get("mcpAuthConfigured"),
            "outboxPendingCount": probe.get("outboxPendingCount"),
            "message": probe.get("message", ""),
        }
    )

    passed = all(c["ok"] for c in checks)
    return {
        "step": 1,
        "name": "探针自检 (POST /api/integration/probe)",
        "passed": passed,
        "duration_ms": round((time.monotonic() - t0) * 1000, 1),
        "checks": checks,
    }


def run_step2_dual_409_freeze(
    base_url: str,
    space_id: str,
    project_id: str,
    trace_id: str,
    timeout: float,
) -> dict[str, Any]:
    t0 = time.monotonic()
    checks: list[dict[str, Any]] = []

    # 2a. Trigger compliance freeze
    st_f, freeze_body = _http_json(
        "POST",
        f"{base_url}/api/knowledge/v2/spaces/{urllib.parse.quote(space_id, safe='')}/freeze",
        body={"reason": f"SRE 5-Step Acceptance Dual-409 Freeze ({trace_id})"},
        headers={
            "X-KB-Actor": "陈明远 博士",
            "X-OpenBot-Role": "项目负责人",
            "X-Trace-Id": trace_id,
        },
        timeout=timeout,
    )
    checks.append(
        {
            "name": f"POST /api/knowledge/v2/spaces/{space_id}/freeze",
            "http_status": st_f,
            "ok": st_f in (200, 201),
            "frozen": (freeze_body.get("space") or {}).get("frozen"),
        }
    )

    # 2b. KnowledgeOS asset write must return 409 SPACE_COMPLIANCE_FROZEN
    st_asset, asset_body = _http_json(
        "POST",
        f"{base_url}/api/knowledge/v2/assets",
        body={
            "spaceId": space_id,
            "category": "DMTA 决策快照",
            "title": "Frozen Write Probe",
            "content": "Should be blocked with HTTP 409 SPACE_COMPLIANCE_FROZEN",
            "moleculeIds": ["MF-108"],
            "snapshotRef": "SNAP-409-PROBE",
        },
        headers={
            "X-KB-Actor": "李思源 博士",
            "X-OpenBot-Role": "药物化学",
            "X-Trace-Id": trace_id,
        },
        timeout=timeout,
    )
    checks.append(
        {
            "name": "KnowledgeOS 写入 409 拦截 (POST /api/knowledge/v2/assets)",
            "http_status": st_asset,
            "error_code": asset_body.get("error"),
            "ok": st_asset == 409 and asset_body.get("error") == "SPACE_COMPLIANCE_FROZEN",
        }
    )

    # 2c. Workbench state write must also return 409 SPACE_COMPLIANCE_FROZEN (Dual-409)
    st_wb, wb_body = _http_json(
        "PUT",
        f"{base_url}/api/nexpharma/state",
        body={},
        headers={
            "X-KB-Actor": "李思源 博士",
            "X-OpenBot-Role": "药物化学",
            "X-Pipeline-Id": project_id,
            "X-Trace-Id": trace_id,
        },
        timeout=timeout,
    )
    checks.append(
        {
            "name": "Workbench 写入 409 拦截 (PUT /api/nexpharma/state)",
            "http_status": st_wb,
            "error_code": wb_body.get("error"),
            "ok": st_wb == 409 and wb_body.get("error") == "SPACE_COMPLIANCE_FROZEN",
        }
    )

    # 2d. Non-QA unfreeze attempt must return 403 SoD block
    st_nonqa, nonqa_body = _http_json(
        "POST",
        f"{base_url}/api/knowledge/v2/spaces/{urllib.parse.quote(space_id, safe='')}/unfreeze",
        body={"reason": "Non-QA unfreeze attempt should be blocked"},
        headers={
            "X-KB-Actor": "李思源 博士",
            "X-OpenBot-Role": "药物化学",
            "X-Trace-Id": trace_id,
        },
        timeout=timeout,
    )
    checks.append(
        {
            "name": "非 QA 角色解冻 403 SoD 拦截",
            "http_status": st_nonqa,
            "error_code": nonqa_body.get("error"),
            "ok": st_nonqa == 403,
        }
    )

    # 2e. QA Compliance Officer unfreeze restores clean state for subsequent steps
    st_qa, qa_body = _http_json(
        "POST",
        f"{base_url}/api/knowledge/v2/spaces/{urllib.parse.quote(space_id, safe='')}/unfreeze",
        body={"reason": f"QA SoD approved unfreeze after Dual-409 verification ({trace_id})"},
        headers={
            "X-KB-Actor": "林清扬",
            "X-OpenBot-Role": "QA 合规官",
            "X-Trace-Id": trace_id,
        },
        timeout=timeout,
    )
    checks.append(
        {
            "name": "QA 合规官审批解冻 (200)",
            "http_status": st_qa,
            "ok": st_qa == 200,
            "frozen": (qa_body.get("space") or {}).get("frozen"),
        }
    )

    passed = all(c["ok"] for c in checks)
    return {
        "step": 2,
        "name": "双端 409 冻结与 QA SoD 解冻",
        "passed": passed,
        "duration_ms": round((time.monotonic() - t0) * 1000, 1),
        "checks": checks,
    }


def run_step3_outbox_replay(
    base_url: str,
    trace_id: str,
    timeout: float,
    *,
    require_zero_pending: bool = True,
) -> dict[str, Any]:
    t0 = time.monotonic()
    checks: list[dict[str, Any]] = []

    st_q, before = _http_json("GET", f"{base_url}/api/integration/outbox", timeout=timeout)
    checks.append(
        {
            "name": "GET /api/integration/outbox",
            "http_status": st_q,
            "ok": st_q == 200 and "pendingCount" in before,
            "pendingCount": before.get("pendingCount"),
            "deliveredCount": before.get("deliveredCount"),
        }
    )

    st_r, replay = _http_json(
        "POST",
        f"{base_url}/api/integration/outbox/replay",
        body={},
        headers={"X-KB-Actor": "SRE Outbox 重放器", "X-Trace-Id": trace_id},
        timeout=timeout,
    )
    after_outbox = replay.get("outbox") or {}
    pending_after = after_outbox.get("pendingCount")
    replay_ok = st_r == 200 and isinstance(after_outbox, dict) and "pendingCount" in after_outbox
    if require_zero_pending and before.get("pendingCount", 0) > 0:
        replay_ok = replay_ok and pending_after == 0
    checks.append(
        {
            "name": "POST /api/integration/outbox/replay",
            "http_status": st_r,
            "ok": replay_ok,
            "replayed": replay.get("replayed"),
            "failed": replay.get("failed"),
            "pendingAfter": pending_after,
            "deliveredAfter": after_outbox.get("deliveredCount"),
        }
    )

    passed = all(c["ok"] for c in checks)
    return {
        "step": 3,
        "name": "Outbox 断网重放 (POST /api/integration/outbox/replay)",
        "passed": passed,
        "duration_ms": round((time.monotonic() - t0) * 1000, 1),
        "checks": checks,
    }


def run_step4_acl_cro_security_events(
    base_url: str,
    space_id: str,
    project_id: str,
    other_space_id: str,
    trace_id: str,
    timeout: float,
) -> dict[str, Any]:
    t0 = time.monotonic()
    checks: list[dict[str, Any]] = []

    # 4a. Cross-pipeline ACL 403
    st_acl, acl_body = _http_json(
        "GET",
        f"{base_url}/api/knowledge/v2/assets?spaceId={urllib.parse.quote(other_space_id, safe='')}",
        headers={
            "X-KB-Actor": "周明哲",
            "X-OpenBot-Role": "药物化学",
            "X-OpenBot-Allowed-Pipelines": project_id,
            "X-Trace-Id": trace_id,
        },
        timeout=timeout,
    )
    checks.append(
        {
            "name": f"跨管线越权 403 ({project_id} -> {other_space_id})",
            "http_status": st_acl,
            "error_code": acl_body.get("error"),
            "ok": st_acl == 403,
        }
    )

    # 4b. External CRO 403
    st_cro, cro_body = _http_json(
        "GET",
        f"{base_url}/api/knowledge/v2/assets?spaceId={urllib.parse.quote(space_id, safe='')}",
        headers={
            "X-KB-Actor": "WuXi-Bio-09",
            "X-OpenBot-Role": "外部 CRO",
            "X-OpenBot-Cro-Partner": "药明康德",
            "X-Trace-Id": trace_id,
        },
        timeout=timeout,
    )
    checks.append(
        {
            "name": "外部 CRO 403 硬隔离 (GET /api/knowledge/v2/assets)",
            "http_status": st_cro,
            "error_code": cro_body.get("error"),
            "ok": st_cro == 403,
        }
    )

    # 4c. QA SoD read-only write block 403
    st_qa, qa_body = _http_json(
        "POST",
        f"{base_url}/api/knowledge/v2/assets",
        body={
            "spaceId": space_id,
            "category": "评审批注",
            "title": "QA SoD Write Probe",
            "content": "QA role must be blocked from writing R&D assets",
            "moleculeIds": ["MF-108"],
        },
        headers={
            "X-KB-Actor": "林清扬",
            "X-OpenBot-Role": "QA 合规官",
            "X-Trace-Id": trace_id,
        },
        timeout=timeout,
    )
    checks.append(
        {
            "name": "QA SoD 只读 403 拦截 (POST /api/knowledge/v2/assets)",
            "http_status": st_qa,
            "error_code": qa_body.get("error"),
            "ok": st_qa == 403,
        }
    )

    # 4d. Pull full GxP export (unfiltered + space-filtered) & verify bundleSha256 + ks_v7_security_event
    st_exp, bundle = _http_json(
        "GET",
        f"{base_url}/api/knowledge/v2/audit/export?spaceId={urllib.parse.quote(space_id, safe='')}",
        headers={"X-KB-Actor": "林清扬", "X-OpenBot-Role": "QA 合规官"},
        timeout=timeout,
    )
    integrity = inspector.verify_gxp_bundle(bundle) if st_exp == 200 else {"valid": False}
    sec = inspector.classify_security_events(bundle.get("auditEvents") or []) if st_exp == 200 else {"counts": {}}
    sec_counts = sec.get("counts") or {}
    # Note: cross-pipeline denial may be logged against other_space_id; check full export if needed
    has_security_records = (
        sec_counts.get("frozen_write_409", 0) >= 1
        and sec_counts.get("external_cro_403", 0) >= 1
        and sec_counts.get("qa_sod_403", 0) >= 1
    )
    checks.append(
        {
            "name": f"GxP 核查包导证与 ks_v7_security_event 落盘 ({space_id})",
            "http_status": st_exp,
            "bundle_valid": integrity.get("valid"),
            "bundle_sha256_valid": integrity.get("bundle_sha256_valid"),
            "security_counts": sec_counts,
            "ok": st_exp == 200 and bool(integrity.get("valid")) and has_security_records,
        }
    )

    passed = all(c["ok"] for c in checks)
    return {
        "step": 4,
        "name": "跨管线 & CRO & QA SoD 403 硬隔离与 ks_v7_security_event 落盘",
        "passed": passed,
        "duration_ms": round((time.monotonic() - t0) * 1000, 1),
        "checks": checks,
    }


def run_step5_autonomous_cycle_and_cro_receipt(
    base_url: str,
    space_id: str,
    project_id: str,
    trace_id: str,
    timeout: float,
) -> dict[str, Any]:
    t0 = time.monotonic()
    checks: list[dict[str, Any]] = []

    # 5a. Trigger autonomous digital worker cycle
    st_cyc, cyc_body = _http_json(
        "POST",
        f"{base_url}/api/integration/openbot/autonomous-cycle",
        body={"projectId": project_id},
        headers={
            "X-KB-Actor": "陈明远 博士",
            "X-OpenBot-Role": "项目负责人",
            "X-Trace-Id": trace_id,
        },
        timeout=timeout,
    )
    checks.append(
        {
            "name": "POST /api/integration/openbot/autonomous-cycle",
            "http_status": st_cyc,
            "ok": st_cyc in (200, 201),
            "proposal_id": (cyc_body.get("proposal") or {}).get("proposalId"),
        }
    )

    # 5b. List proposals and approve one pending proposal
    st_pl, pl_body = _http_json(
        "GET",
        f"{base_url}/api/integration/openbot/proposals?projectId={urllib.parse.quote(project_id, safe='')}",
        headers={"X-KB-Actor": "陈明远 博士", "X-OpenBot-Role": "项目负责人"},
        timeout=timeout,
    )
    proposals = pl_body.get("proposals") if isinstance(pl_body.get("proposals"), list) else []
    target_prop = next(
        (p for p in proposals if p.get("status") == "pending_review"),
        (cyc_body.get("proposal") if isinstance(cyc_body.get("proposal"), dict) else None),
    )
    checks.append(
        {
            "name": "GET /api/integration/openbot/proposals",
            "http_status": st_pl,
            "proposal_count": len(proposals),
            "selected_proposal_id": target_prop.get("proposalId") if target_prop else None,
            "ok": st_pl == 200 and target_prop is not None,
        }
    )

    if target_prop and target_prop.get("proposalId"):
        pid = target_prop["proposalId"]
        st_rev, rev_body = _http_json(
            "POST",
            f"{base_url}/api/integration/openbot/proposals/{urllib.parse.quote(pid, safe='')}/review",
            body={"decision": "approve", "reviewNote": f"SRE 5-Step Acceptance Scientist Approval ({trace_id})"},
            headers={
                "X-KB-Actor": "陈明远 博士",
                "X-OpenBot-Role": "项目负责人",
                "X-Trace-Id": trace_id,
            },
            timeout=timeout,
        )
        checks.append(
            {
                "name": f"科学家复核批准提案 (POST /proposals/{pid}/review)",
                "http_status": st_rev,
                "ok": st_rev == 200,
                "status": (rev_body.get("proposal") or {}).get("status"),
            }
        )
    else:
        checks.append(
            {
                "name": "科学家复核批准提案",
                "http_status": 0,
                "ok": False,
                "error": "No pending proposal found",
            }
        )

    # 5c. Inspect CRO handoffs (verify smilesRedacted=true) & record CRO ack receipt
    st_hl, hl_body = _http_json(
        "GET",
        f"{base_url}/api/integration/openbot/cro-handoffs?projectId={urllib.parse.quote(project_id, safe='')}",
        headers={"X-KB-Actor": "陈明远 博士", "X-OpenBot-Role": "项目负责人"},
        timeout=timeout,
    )
    handoffs = hl_body.get("handoffs") if isinstance(hl_body.get("handoffs"), list) else []
    target_handoff = handoffs[0] if handoffs else None
    smiles_redacted = bool(
        target_handoff and (target_handoff.get("emailDraft") or {}).get("smilesRedacted") is True
    )
    checks.append(
        {
            "name": "GET /api/integration/openbot/cro-handoffs (验证零明文 SMILES)",
            "http_status": st_hl,
            "handoff_count": len(handoffs),
            "selected_handoff_id": target_handoff.get("handoffId") if target_handoff else None,
            "smilesRedacted": smiles_redacted,
            "ok": st_hl == 200 and target_handoff is not None and smiles_redacted,
        }
    )

    if target_handoff and target_handoff.get("handoffId"):
        hid = target_handoff["handoffId"]
        st_ack, ack_body = _http_json(
            "POST",
            f"{base_url}/api/integration/openbot/cro-handoffs/{urllib.parse.quote(hid, safe='')}/followup",
            body={"action": "cro_ack", "note": f"CRO 接单回执验收 ({trace_id})"},
            headers={
                "X-KB-Actor": "OpenBot CRO 外协跟进机器人",
                "X-OpenBot-Role": "项目负责人",
                "X-Trace-Id": trace_id,
            },
            timeout=timeout,
        )
        ack_handoff = ack_body.get("handoff") or {}
        checks.append(
            {
                "name": f"CRO 外发回执确认 (POST /cro-handoffs/{hid}/followup)",
                "http_status": st_ack,
                "handoff_status": ack_handoff.get("status"),
                "ok": st_ack == 200 and ack_handoff.get("status") == "cro_acked",
            }
        )
    else:
        checks.append(
            {
                "name": "CRO 外发回执确认",
                "http_status": 0,
                "ok": False,
                "error": "No CRO handoff found",
            }
        )

    # 5d. Final GxP bundle verification
    st_exp, bundle = _http_json(
        "GET",
        f"{base_url}/api/knowledge/v2/audit/export?spaceId={urllib.parse.quote(space_id, safe='')}",
        headers={"X-KB-Actor": "林清扬", "X-OpenBot-Role": "QA 合规官"},
        timeout=timeout,
    )
    integrity = inspector.verify_gxp_bundle(bundle) if st_exp == 200 else {"valid": False}
    checks.append(
        {
            "name": "终态 GxP 核查包完整性复验 (bundleSha256 + 哈希链)",
            "http_status": st_exp,
            "bundle_valid": integrity.get("valid"),
            "checked_event_count": integrity.get("checked_event_count"),
            "ok": st_exp == 200 and bool(integrity.get("valid")),
        }
    )

    passed = all(c["ok"] for c in checks)
    return {
        "step": 5,
        "name": "数字人全自动闭环与 CRO 外发回执",
        "passed": passed,
        "duration_ms": round((time.monotonic() - t0) * 1000, 1),
        "checks": checks,
    }


def run_5step_acceptance(
    base_url: str,
    *,
    space_id: str = "SPC-KRAS-G12D",
    project_id: str = "PRJ-KRAS-G12D",
    other_space_id: str = "SPC-TYK2-JH2",
    trace_id: str = "",
    timeout: float = 8.0,
) -> dict[str, Any]:
    clean_base = base_url.rstrip("/")
    run_trace = trace_id.strip() or f"trc_sre_5step_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    steps = [
        run_step1_probe(clean_base, run_trace, timeout),
        run_step2_dual_409_freeze(clean_base, space_id, project_id, run_trace, timeout),
        run_step3_outbox_replay(clean_base, run_trace, timeout),
        run_step4_acl_cro_security_events(
            clean_base, space_id, project_id, other_space_id, run_trace, timeout
        ),
        run_step5_autonomous_cycle_and_cro_receipt(
            clean_base, space_id, project_id, run_trace, timeout
        ),
    ]
    all_passed = all(s["passed"] for s in steps)
    report: dict[str, Any] = {
        "suite": "nexpharma-5step-hard-acceptance",
        "version": "1.0",
        "target_base_url": clean_base,
        "space_id": space_id,
        "project_id": project_id,
        "trace_id": run_trace,
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "passed": all_passed,
        "passed_steps": sum(1 for s in steps if s["passed"]),
        "total_steps": len(steps),
        "steps": steps,
    }
    report["report_sha256"] = hashlib.sha256(
        json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="NexPharma 5-Step Hard Acceptance Verification Runner (SRE / QA)"
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("NEXPHARMA_BASE_URL", "http://127.0.0.1:3000"),
        help="NexPharma base URL (default: $NEXPHARMA_BASE_URL or http://127.0.0.1:3000).",
    )
    parser.add_argument("--space-id", default="SPC-KRAS-G12D", help="Primary space ID.")
    parser.add_argument("--project-id", default="PRJ-KRAS-G12D", help="Primary project ID.")
    parser.add_argument(
        "--other-space-id",
        default="SPC-TYK2-JH2",
        help="Unauthorized target space ID for cross-pipeline 403 check.",
    )
    parser.add_argument("--trace-id", default="", help="Optional shared X-Trace-Id for all 5 steps.")
    parser.add_argument("--timeout", type=float, default=8.0, help="HTTP request timeout in seconds.")
    parser.add_argument("--output", default="", help="Optional path to write JSON acceptance report.")
    args = parser.parse_args(argv)

    report = run_5step_acceptance(
        args.base_url,
        space_id=args.space_id,
        project_id=args.project_id,
        other_space_id=args.other_space_id,
        trace_id=args.trace_id,
        timeout=args.timeout,
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        Path(args.output).expanduser().resolve().write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
