"""Offline unit tests for NexPharma GxP Inspector, Ops-Console View 5, and 5-Step Acceptance Runner."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
for p in (REPO_ROOT / "ops-console", REPO_ROOT / "scripts"):
    if p.exists() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

import app as ops_app  # noqa: E402
import nexpharma_5step_acceptance as acceptance  # noqa: E402
import nexpharma_gxp_inspect as gxp_cli  # noqa: E402
import nexpharma_inspector as inspector  # noqa: E402


class _MockNexPharmaState:
    """In-memory mock of NexPharma server.ts for offline 5-step acceptance & bundle pull tests."""

    def __init__(self, *, tamper_bundle: bool = False) -> None:
        self.tamper_bundle = tamper_bundle
        self.frozen = False
        self.freeze_reason: str | None = None
        self.outbox_pending = 1
        self.outbox_delivered = 2
        self.proposals: list[dict[str, Any]] = []
        self.handoffs: list[dict[str, Any]] = [
            {
                "handoffId": "OB-CRO-041",
                "taskId": "EXP-2026-041",
                "spaceId": "SPC-KRAS-G12D",
                "projectId": "PRJ-KRAS-G12D",
                "status": "email_sent",
                "maskedSampleCodes": ["LOT-MASKED-MF-112"],
                "emailDraft": {"smilesRedacted": True, "subject": "Masked CRO Task"},
            }
        ]
        self.audit_chain: list[dict[str, Any]] = []
        self.prev_hash = inspector.GENESIS_PREV_HASH
        self.event_seq = 0
        self.assets: list[dict[str, Any]] = [
            {
                "docId": "DOC-PCC-MF108-01",
                "version": "v1.0",
                "category": "DMTA 决策快照",
                "title": "MF-108 PCC 核心母核决策",
                "moleculeIds": ["MF-108"],
                "ipClassification": "CONFIDENTIAL_IP",
                "llmChannelPolicy": "PRIVATE_VPC_ONLY",
                "smilesRedacted": False,
                "smilesOrSeq": "CC1=C(F)C=C(C2=NC=NC3=C2CCN(C)C3)C=C1",
                "excerpt": "SMILES: CC1=C(F)C=C(C2=NC=NC3=C2CCN(C)C3)C=C1",
                "uri": "kb://org/pharma-demo-tenant/doc/DOC-PCC-MF108-01@v1.0#chunk=chunk-01",
                "sha256": inspector.sha256_hex("DOC-PCC-MF108-01"),
                "snapshotRef": "SNAP-R3-1129",
                "createdAt": "2026-12-04 09:00:00",
            }
        ]

    def append_audit(
        self,
        *,
        space_id: str,
        project_id: str,
        actor: str,
        role: str,
        event_type: str,
        http_status: int,
        target_id: str,
        summary: str,
        trace_id: str,
        actor_type: str = "HUMAN",
        agent_id: str = "nexpharma-workbench",
        signature_meaning: str = "",
        policy_decision: str = "ALLOW",
        security_event: bool = False,
    ) -> dict[str, Any]:
        self.event_seq += 1
        v21: dict[str, Any] = {
            "tenant_id": "pharma-demo-tenant",
            "space_id": space_id,
            "pipeline_code": project_id,
            "candidate_id": "MF-108",
            "snap_id": "SNAP-R3-1129",
            "kb_snapshot_version": f"kb-v7.{len(self.assets)}",
            "model_version": "NexDock-3D-v1.4",
            "trace_id": trace_id,
            "actor": actor,
            "actor_type": actor_type,
            "agent": agent_id,
            "agent_id": agent_id,
            "purpose": "pharma_rd_governance",
            "request_id": f"req_{self.event_seq:03d}",
            "policy_decision": policy_decision,
        }
        if signature_meaning:
            v21["signature_meaning"] = signature_meaning
        if security_event or http_status in (403, 409):
            v21["security_event_schema"] = "ks_v7_security_event"

        evt = inspector.build_signed_event(
            prev_hash=self.prev_hash,
            event_id=f"EVT-MOCK-{self.event_seq:03d}",
            space_id=space_id,
            project_id=project_id,
            actor=actor,
            role=role,
            event_type=event_type,
            http_status=http_status,
            target_id=target_id,
            summary=summary,
            snapshot_ref="SNAP-R3-1129 · v1.4",
            timestamp=f"2026-12-04 10:00:{self.event_seq:02d}",
            v21_trace=v21,
        )
        self.prev_hash = evt["entryHash"]
        self.audit_chain.insert(0, evt)
        return evt

    def export_bundle(self, space_id: str | None) -> dict[str, Any]:
        events = (
            [e for e in self.audit_chain if e["spaceId"] == space_id]
            if space_id
            else list(self.audit_chain)
        )
        bundle_core = {
            "schemaVersion": "KnowledgeOS-GxP-SoD-Export/v2.2",
            "tenantId": "pharma-demo-tenant",
            "exportedAt": "2026-12-04 10:05:00",
            "viewerRole": "QA 合规官",
            "ipRedactionApplied": False,
            "space": {
                "spaceId": space_id or "SPC-KRAS-G12D",
                "projectId": "PRJ-KRAS-G12D",
                "pipelineCode": "PRJ-KRAS-G12D",
                "frozen": self.frozen,
                "freezeReason": self.freeze_reason,
            },
            "chainValid": True,
            "securitySummary": {
                "totalAuditEvents": len(events),
                "governedAssetCount": len(self.assets),
                "blocked409Count": sum(1 for e in events if e["httpStatus"] == 409),
                "blocked403Count": sum(1 for e in events if e["httpStatus"] == 403),
                "citationVerifyCount": 0,
                "confidentialIpAssetCount": 1,
            },
            "assets": self.assets,
            "auditEvents": events,
        }
        sha = inspector.compute_nexpharma_bundle_sha256(bundle_core)
        if self.tamper_bundle:
            sha = "0" * 64
        return {**bundle_core, "bundleSha256": sha}


def _make_mock_nexpharma_handler(state: _MockNexPharmaState):
    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args) -> None:
            return

        def _hdr(self, name: str, default: str = "") -> str:
            raw = self.headers.get(name, "")
            return urllib.parse.unquote(raw).strip() if raw else default

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            return json.loads(raw) if raw.strip() else {}

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            role = self._hdr("X-OpenBot-Role", "研发评审负责人")
            actor = self._hdr("X-KB-Actor", "测试用户")
            trace_id = self._hdr("X-Trace-Id", "trc_mock_default")
            allowed = [x.strip() for x in self._hdr("X-OpenBot-Allowed-Pipelines").split(",") if x.strip()]

            if parsed.path == "/api/health":
                return self._send_json(
                    200,
                    {"ok": True, "gateway": {"mode": "simulation", "chainValid": True}},
                )
            if parsed.path == "/api/integration/outbox":
                return self._send_json(
                    200,
                    {"pendingCount": state.outbox_pending, "deliveredCount": state.outbox_delivered},
                )
            if parsed.path == "/api/knowledge/v2/assets":
                space_id = (qs.get("spaceId") or ["SPC-KRAS-G12D"])[0]
                if role == "外部 CRO":
                    state.append_audit(
                        space_id="SPC-KRAS-G12D",
                        project_id="PRJ-KRAS-G12D",
                        actor=actor,
                        role=role,
                        event_type="CRO_ACCESS_DENIED_403",
                        http_status=403,
                        target_id=space_id,
                        summary="外部 CRO 403 硬隔离拦截",
                        trace_id=trace_id,
                        policy_decision="DENY_AUTH_403",
                        security_event=True,
                    )
                    return self._send_json(403, {"error": "CRO_ACCESS_DENIED"})
                if allowed and space_id not in allowed and "PRJ-TYK2-JH2" not in allowed and space_id == "SPC-TYK2-JH2":
                    state.append_audit(
                        space_id="SPC-KRAS-G12D",
                        project_id="PRJ-KRAS-G12D",
                        actor=actor,
                        role=role,
                        event_type="PIPELINE_ACL_DENIED_403",
                        http_status=403,
                        target_id=space_id,
                        summary="跨管线越权 403 拦截",
                        trace_id=trace_id,
                        policy_decision="DENY_AUTH_403",
                        security_event=True,
                    )
                    return self._send_json(403, {"error": "PIPELINE_ACL_DENIED"})
                return self._send_json(200, {"assets": state.assets})
            if parsed.path == "/api/knowledge/v2/audit/export":
                space_id = (qs.get("spaceId") or [None])[0]
                return self._send_json(200, state.export_bundle(space_id))
            if parsed.path == "/api/integration/openbot/proposals":
                return self._send_json(200, {"proposals": state.proposals})
            if parsed.path == "/api/integration/openbot/cro-handoffs":
                return self._send_json(200, {"handoffs": state.handoffs})
            self._send_json(404, {"error": "NOT_FOUND"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            body = self._read_json()
            role = self._hdr("X-OpenBot-Role", "研发评审负责人")
            actor = self._hdr("X-KB-Actor", "测试用户")
            trace_id = self._hdr("X-Trace-Id", "trc_mock_default")

            if parsed.path == "/api/integration/probe":
                return self._send_json(
                    200,
                    {
                        "ok": True,
                        "mode": "simulation",
                        "liveConfigured": False,
                        "hmacConfigured": True,
                        "mcpAuthConfigured": True,
                        "corsAllowedOriginsCount": 2,
                        "outboxPendingCount": state.outbox_pending,
                        "message": "Probe OK",
                    },
                )
            if parsed.path.endswith("/freeze"):
                state.frozen = True
                state.freeze_reason = body.get("reason", "Frozen")
                state.append_audit(
                    space_id="SPC-KRAS-G12D",
                    project_id="PRJ-KRAS-G12D",
                    actor=actor,
                    role=role,
                    event_type="SPACE_FROZEN",
                    http_status=200,
                    target_id="SPC-KRAS-G12D",
                    summary="触发申报期只读冻结",
                    trace_id=trace_id,
                    signature_meaning="合规冻结签核",
                )
                return self._send_json(200, {"space": {"spaceId": "SPC-KRAS-G12D", "frozen": True}})
            if parsed.path.endswith("/unfreeze"):
                if role != "QA 合规官":
                    state.append_audit(
                        space_id="SPC-KRAS-G12D",
                        project_id="PRJ-KRAS-G12D",
                        actor=actor,
                        role=role,
                        event_type="SOD_WRITE_BLOCKED_403",
                        http_status=403,
                        target_id="SPC-KRAS-G12D",
                        summary="非 QA 角色解冻 403 SoD 拦截",
                        trace_id=trace_id,
                        policy_decision="DENY_AUTH_403",
                        security_event=True,
                    )
                    return self._send_json(403, {"error": "SOD_UNFREEZE_QA_ONLY"})
                state.frozen = False
                state.append_audit(
                    space_id="SPC-KRAS-G12D",
                    project_id="PRJ-KRAS-G12D",
                    actor=actor,
                    role=role,
                    event_type="SPACE_UNFROZEN",
                    http_status=200,
                    target_id="SPC-KRAS-G12D",
                    summary="QA 合规官审批解冻",
                    trace_id=trace_id,
                    signature_meaning="QA 解冻复核签章",
                )
                return self._send_json(200, {"space": {"spaceId": "SPC-KRAS-G12D", "frozen": False}})
            if parsed.path == "/api/knowledge/v2/assets":
                if role == "QA 合规官":
                    state.append_audit(
                        space_id="SPC-KRAS-G12D",
                        project_id="PRJ-KRAS-G12D",
                        actor=actor,
                        role=role,
                        event_type="SOD_WRITE_BLOCKED_403",
                        http_status=403,
                        target_id="MF-108",
                        summary="QA 合规官只读职责分离拦截",
                        trace_id=trace_id,
                        policy_decision="DENY_AUTH_403",
                        security_event=True,
                    )
                    return self._send_json(403, {"error": "SOD_READ_ONLY_QA"})
                if state.frozen:
                    state.append_audit(
                        space_id="SPC-KRAS-G12D",
                        project_id="PRJ-KRAS-G12D",
                        actor=actor,
                        role=role,
                        event_type="COMPLIANCE_WRITE_BLOCKED_409",
                        http_status=409,
                        target_id="MF-108",
                        summary="冻结态写入 409 拦截",
                        trace_id=trace_id,
                        policy_decision="DENY_FROZEN_409",
                        security_event=True,
                    )
                    return self._send_json(409, {"error": "SPACE_COMPLIANCE_FROZEN"})
                return self._send_json(201, {"asset": {"docId": "DOC-NEW"}})
            if parsed.path == "/api/integration/outbox/replay":
                replayed = state.outbox_pending
                state.outbox_delivered += replayed
                state.outbox_pending = 0
                state.append_audit(
                    space_id="SPC-KRAS-G12D",
                    project_id="PRJ-KRAS-G12D",
                    actor="Outbox Worker",
                    role="SYSTEM",
                    event_type="OUTBOX_REPLAYED",
                    http_status=200,
                    target_id="SPC-KRAS-G12D",
                    summary="Outbox 断网重放完成",
                    trace_id=trace_id,
                    actor_type="SYSTEM",
                    agent_id="nexpharma-outbox-replayer",
                )
                return self._send_json(
                    200,
                    {
                        "replayed": replayed,
                        "failed": 0,
                        "outbox": {
                            "pendingCount": state.outbox_pending,
                            "deliveredCount": state.outbox_delivered,
                        },
                    },
                )
            if parsed.path == "/api/integration/openbot/autonomous-cycle":
                prop = {
                    "proposalId": "PROP-AUTO-001",
                    "projectId": "PRJ-KRAS-G12D",
                    "status": "pending_review",
                    "traceId": trace_id,
                }
                state.proposals.insert(0, prop)
                state.append_audit(
                    space_id="SPC-KRAS-G12D",
                    project_id="PRJ-KRAS-G12D",
                    actor="OpenBot 转化医学副驾",
                    role="OpenBot Bot",
                    event_type="AGENT_PROPOSAL_SUBMITTED",
                    http_status=201,
                    target_id="PROP-AUTO-001",
                    summary="数字人自动巡检提交提案",
                    trace_id=trace_id,
                    actor_type="HUMAN_CONFIRMED_AGENT",
                    agent_id="openbot-pcc-copilot",
                )
                return self._send_json(200, {"proposal": prop})
            if parsed.path.startswith("/api/integration/openbot/proposals/") and parsed.path.endswith("/review"):
                pid = parsed.path.split("/")[-2]
                for p in state.proposals:
                    if p["proposalId"] == pid:
                        p["status"] = "approved"
                        state.append_audit(
                            space_id="SPC-KRAS-G12D",
                            project_id="PRJ-KRAS-G12D",
                            actor=actor,
                            role=role,
                            event_type="AGENT_PROPOSAL_APPROVED",
                            http_status=200,
                            target_id=pid,
                            summary="科学家复核批准提案",
                            trace_id=trace_id,
                            signature_meaning="批准数字人提案执行",
                        )
                        return self._send_json(200, {"proposal": p})
                return self._send_json(404, {"error": "PROPOSAL_NOT_FOUND"})
            if parsed.path.startswith("/api/integration/openbot/cro-handoffs/") and parsed.path.endswith("/followup"):
                hid = parsed.path.split("/")[-2]
                for h in state.handoffs:
                    if h["handoffId"] == hid:
                        h["status"] = "cro_acked"
                        state.append_audit(
                            space_id="SPC-KRAS-G12D",
                            project_id="PRJ-KRAS-G12D",
                            actor=actor,
                            role=role,
                            event_type="CRO_BOT_FOLLOWUP",
                            http_status=200,
                            target_id=hid,
                            summary="CRO 接单回执确认",
                            trace_id=trace_id,
                            actor_type="HUMAN_CONFIRMED_AGENT",
                            agent_id="openbot-cro-coordinator",
                        )
                        return self._send_json(200, {"handoff": h})
                return self._send_json(404, {"error": "HANDOFF_NOT_FOUND"})
            self._send_json(404, {"error": "NOT_FOUND"})

        def do_PUT(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            _ = self._read_json()
            if parsed.path == "/api/nexpharma/state" and state.frozen:
                state.append_audit(
                    space_id="SPC-KRAS-G12D",
                    project_id="PRJ-KRAS-G12D",
                    actor=self._hdr("X-KB-Actor", "科学家"),
                    role=self._hdr("X-OpenBot-Role", "药物化学"),
                    event_type="COMPLIANCE_WRITE_BLOCKED_409",
                    http_status=409,
                    target_id="PRJ-KRAS-G12D",
                    summary="Workbench 冻结态写入 409 拦截",
                    trace_id=self._hdr("X-Trace-Id", "trc_mock_default"),
                    policy_decision="DENY_FROZEN_409",
                    security_event=True,
                )
                return self._send_json(409, {"error": "SPACE_COMPLIANCE_FROZEN"})
            return self._send_json(200, {"ok": True})

    return _Handler


class TestNexPharmaInspectorCore(unittest.TestCase):
    def test_valid_bundle_and_tamper_detection(self) -> None:
        bundle = inspector.build_builtin_sample_bundle()
        res = inspector.verify_gxp_bundle(bundle)
        self.assertTrue(res["valid"])
        self.assertTrue(res["bundle_sha256_valid"])
        self.assertTrue(res["entry_hashes_valid"])
        self.assertTrue(res["chain_continuity_valid"])
        self.assertEqual(res["checked_event_count"], 9)

        # Tamper bundleSha256
        tampered_sha = copy.deepcopy(bundle)
        tampered_sha["bundleSha256"] = "f" * 64
        res_bad_sha = inspector.verify_gxp_bundle(tampered_sha)
        self.assertFalse(res_bad_sha["valid"])
        self.assertFalse(res_bad_sha["bundle_sha256_valid"])

        # Tamper an audit event summary AND recompute bundleSha256 -> entryHash must still catch it!
        tampered_evt = copy.deepcopy(bundle)
        tampered_evt["auditEvents"][0]["summary"] = "TAMPERED SUMMARY"
        tampered_evt["bundleSha256"] = inspector.compute_nexpharma_bundle_sha256(tampered_evt)
        res_bad_evt = inspector.verify_gxp_bundle(tampered_evt)
        self.assertFalse(res_bad_evt["valid"])
        self.assertTrue(res_bad_evt["bundle_sha256_valid"])
        self.assertFalse(res_bad_evt["entry_hashes_valid"])
        self.assertIn(tampered_evt["auditEvents"][0]["eventId"], res_bad_evt["tampered_event_ids"])

    def test_cross_repo_timeline_dual_track_and_security_buckets(self) -> None:
        bundle = inspector.build_builtin_sample_bundle()
        report = inspector.build_inspection_report(bundle, inspector_role="qa_compliance")

        self.assertTrue(report["integrity"]["valid"])
        self.assertEqual(report["access_mode"], "READ_ONLY_SOD")

        # Timeline correlation with all 7 global keys
        e2e = next(t for t in report["timelines"] if t["trace_id"] == "trc_kras_pcc_20261204")
        gk = e2e["global_keys"]
        self.assertEqual(gk["tenant_id"], "pharma-demo-tenant")
        self.assertEqual(gk["pipeline_code"], "PRJ-KRAS-G12D")
        self.assertEqual(gk["candidate_id"], "MF-108")
        self.assertTrue(gk["snap_id"])
        self.assertEqual(gk["kb_snapshot_version"], "kb-v7.6")
        self.assertEqual(gk["model_version"], "NexDock-3D-v1.4")
        self.assertTrue(e2e["stage_coverage"]["is_complete_e2e_chain"])
        self.assertTrue(e2e["stage_coverage"]["openbot_proposal"])
        self.assertTrue(e2e["stage_coverage"]["scientist_review_pcc"])
        self.assertTrue(e2e["stage_coverage"]["knowledgeos_ingest_freeze"])
        self.assertTrue(e2e["stage_coverage"]["security_interception"])

        # Dual-track actor display
        actors = report["dual_track_actors"]
        self.assertGreaterEqual(actors["counts_by_actor_type"]["HUMAN"], 1)
        self.assertGreaterEqual(actors["counts_by_actor_type"]["HUMAN_CONFIRMED_AGENT"], 1)
        self.assertGreaterEqual(actors["counts_by_actor_type"]["SYSTEM"], 1)
        self.assertIn("openbot-pcc-copilot", actors["counts_by_agent_id"])
        self.assertGreaterEqual(actors["signed_event_count"], 3)

        # ks_v7_security_event 4-bucket classification
        sec = report["security_events"]
        self.assertEqual(sec["total_security_events"], 4)
        self.assertEqual(sec["counts"]["cross_pipeline_403"], 1)
        self.assertEqual(sec["counts"]["qa_sod_403"], 1)
        self.assertEqual(sec["counts"]["external_cro_403"], 1)
        self.assertEqual(sec["counts"]["frozen_write_409"], 1)

    def test_role_based_confidential_ip_redaction(self) -> None:
        bundle = inspector.build_builtin_sample_bundle()
        raw_smiles = "CC1=C(F)C=C(C2=NC=NC3=C2CCN(C)C3)C=C1"

        # 1. Internal QA Compliance Officer keeps asset title and full metadata
        qa_report = inspector.build_inspection_report(bundle, inspector_role="qa_compliance")
        qa_conf = next(a for a in qa_report["assets"] if a["ipClassification"] == "CONFIDENTIAL_IP")
        self.assertTrue(qa_report["integrity"]["valid"])
        self.assertIn("MF-108 PCC", qa_conf["title"])
        self.assertEqual(qa_conf["redaction_level"], "INTERNAL_QA_FULL_METADATA")

        # 2. External Regulatory Inspector keeps title & GxP integrity, redacts raw SMILES/structure
        reg_report = inspector.build_inspection_report(bundle, inspector_role="regulator_readonly")
        reg_conf = next(a for a in reg_report["assets"] if a["ipClassification"] == "CONFIDENTIAL_IP")
        self.assertTrue(reg_report["integrity"]["valid"])
        self.assertIn("MF-108 PCC", reg_conf["title"])
        self.assertEqual(reg_conf["smilesOrSeq"], "[CONFIDENTIAL_IP_STRUCTURE_REDACTED]")
        self.assertNotIn(raw_smiles, reg_conf["excerpt"])
        self.assertIn("CONFIDENTIAL_SMILES_REF::MF-108:", reg_conf["excerpt"])
        # Summary in audit events also has raw SMILES redacted
        serialized_steps = json.dumps(reg_report["timelines"], ensure_ascii=False)
        self.assertNotIn(raw_smiles, serialized_steps)

        # 3. External CRO masks title AND all structure/excerpt fields
        cro_report = inspector.build_inspection_report(bundle, inspector_role="external_cro")
        cro_conf = next(a for a in cro_report["assets"] if a["ipClassification"] == "CONFIDENTIAL_IP")
        self.assertTrue(cro_report["integrity"]["valid"])
        self.assertEqual(cro_conf["title"], "[CONFIDENTIAL_IP REDACTED]")
        self.assertEqual(cro_conf["excerpt"], "[CONFIDENTIAL_IP_STRUCTURE_REDACTED]")
        self.assertEqual(cro_conf["smilesOrSeq"], "[CONFIDENTIAL_IP_STRUCTURE_REDACTED]")

    def test_cli_local_file_import_valid_and_tampered(self) -> None:
        bundle = inspector.build_builtin_sample_bundle()
        with tempfile.TemporaryDirectory() as tmpdir:
            valid_path = Path(tmpdir) / "valid.json"
            tampered_path = Path(tmpdir) / "tampered.json"
            out_path = Path(tmpdir) / "report.json"

            valid_path.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
            rc_ok = gxp_cli.main(
                ["--file", str(valid_path), "--role", "regulator_readonly", "--output", str(out_path)]
            )
            self.assertEqual(rc_ok, 0)
            rep = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertTrue(rep["integrity"]["valid"])

            bad = copy.deepcopy(bundle)
            bad["bundleSha256"] = "deadbeef" * 8
            tampered_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            rc_fail = gxp_cli.main(
                ["--file", str(tampered_path), "--role", "regulator_readonly", "--output", str(out_path)]
            )
            self.assertEqual(rc_fail, 2)


class TestOpsConsoleView5And5StepAcceptance(unittest.TestCase):
    def setUp(self) -> None:
        self.mock_state = _MockNexPharmaState()
        self.np_server = ThreadingHTTPServer(
            ("127.0.0.1", 0), _make_mock_nexpharma_handler(self.mock_state)
        )
        self.np_port = self.np_server.server_address[1]
        self.np_base = f"http://127.0.0.1:{self.np_port}"
        threading.Thread(target=self.np_server.serve_forever, daemon=True).start()

        self.ops_server = ThreadingHTTPServer(("127.0.0.1", 0), ops_app.Handler)
        self.ops_port = self.ops_server.server_address[1]
        self.ops_base = f"http://127.0.0.1:{self.ops_port}"
        threading.Thread(target=self.ops_server.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.np_server.shutdown()
        self.np_server.server_close()
        self.ops_server.shutdown()
        self.ops_server.server_close()

    def test_5step_acceptance_passes_and_ops_console_pulls_live_bundle(self) -> None:
        report = acceptance.run_5step_acceptance(
            self.np_base,
            space_id="SPC-KRAS-G12D",
            project_id="PRJ-KRAS-G12D",
            other_space_id="SPC-TYK2-JH2",
            trace_id="trc_unit_test_5step",
        )
        self.assertTrue(report["passed"], json.dumps(report, ensure_ascii=False, indent=2))
        self.assertEqual(report["passed_steps"], 5)
        self.assertEqual(report["total_steps"], 5)
        self.assertEqual(len(report["report_sha256"]), 64)

        # Now query ops-console View 5 pulling live from the mocked NexPharma server!
        url = (
            f"{self.ops_base}/api/view/nexpharma-audit?mode=live"
            f"&base_url={urllib.parse.quote(self.np_base, safe='')}"
            f"&space_id=SPC-KRAS-G12D&role=regulator_readonly"
        )
        with urllib.request.urlopen(url, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            view_data = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(view_data["integrity"]["valid"])
        self.assertEqual(view_data["security_events"]["counts"]["cross_pipeline_403"], 1)
        self.assertEqual(view_data["security_events"]["counts"]["external_cro_403"], 1)
        self.assertGreaterEqual(view_data["security_events"]["counts"]["qa_sod_403"], 2)
        self.assertGreaterEqual(view_data["security_events"]["counts"]["frozen_write_409"], 2)

        # CSV export route
        csv_url = f"{self.ops_base}/api/view/nexpharma-audit/export?mode=sample&format=csv&role=regulator_readonly"
        with urllib.request.urlopen(csv_url, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
            csv_body = resp.read().decode("utf-8-sig")
            self.assertIn("trace_id,tenant_id,pipeline_code,candidate_id", csv_body)

        # Read-only SoD: POST must be rejected
        req = urllib.request.Request(
            f"{self.ops_base}/api/view/nexpharma-audit", method="POST", data=b"{}"
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertIn(ctx.exception.code, (404, 405, 501))

    def test_5step_acceptance_fails_on_tampered_bundle_sha256(self) -> None:
        self.mock_state.tamper_bundle = True
        report = acceptance.run_5step_acceptance(self.np_base, trace_id="trc_tamper_test")
        self.assertFalse(report["passed"])
        step4 = report["steps"][3]
        step5 = report["steps"][4]
        self.assertFalse(step4["passed"])
        self.assertFalse(step5["passed"])


if __name__ == "__main__":
    unittest.main()
