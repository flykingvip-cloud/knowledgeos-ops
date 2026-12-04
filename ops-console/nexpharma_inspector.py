"""NexPharma GxP Audit Inspector & Cross-Repo Timeline Correlator (Read-Only SoD).

Strictly read-only verification and inspection engine for QA compliance officers,
regulatory inspectors (药监只读核查), and SRE acceptance:
- Exact bundleSha256 & SHA-256 event hash-chain verification aligned with
  NexPharma `src/server/knowledgeGateway.ts` (`exportComplianceBundle` / `verifyAuditChain`).
- Cross-repo global primary key timeline correlation by `trace_id` joined with
  `tenant_id`, `pipeline_code`, `candidate_id`, `snap_id`, `kb_snapshot_version`,
  and `model_version`.
- Dual-track actor breakdown (`HUMAN` vs `HUMAN_CONFIRMED_AGENT` vs `SYSTEM`),
  `agent_id`, and `signature_meaning`.
- Highlighting & 4-bucket classification of `ks_v7_security_event` interceptions
  (403 cross-pipeline ACL, 403 QA SoD read-only, 403 external CRO, 409 frozen write).
- Role-based `CONFIDENTIAL_IP` structure / SMILES redaction (`regulator_readonly`,
  `qa_compliance`, `external_cro`).
"""
from __future__ import annotations

import copy
import csv
import hashlib
import hmac
import io
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pharma_compliance_v12 as _pharma_v12

INSPECTOR_VERSION = "1.3"
GENESIS_PREV_HASH = "0" * 64

VALID_INSPECTOR_ROLES = {
    "regulator_readonly": "外部药监核查员",
    "qa_compliance": "内部 QA 合规官",
    "external_cro": "外部 CRO",
}

ROLE_ALIASES = {
    "regulator_readonly": "regulator_readonly",
    "regulator": "regulator_readonly",
    "外部药监核查员": "regulator_readonly",
    "药监核查员": "regulator_readonly",
    "qa_compliance": "qa_compliance",
    "qa": "qa_compliance",
    "内部 qa 合规官": "qa_compliance",
    "qa 合规官": "qa_compliance",
    "external_cro": "external_cro",
    "cro": "external_cro",
    "外部 cro": "external_cro",
}

GLOBAL_CORRELATION_KEYS = (
    "trace_id",
    "tenant_id",
    "pipeline_code",
    "candidate_id",
    "snap_id",
    "kb_snapshot_version",
    "model_version",
)

STAGE_OPENBOT_PROPOSAL = frozenset(
    {
        "AGENT_PROPOSAL_SUBMITTED",
        "DOMAIN_EVENT_EMITTED",
        "MCP_TOOL_INVOKED",
        "AI4S_JOB_SUBMITTED",
        "CRO_BOT_HANDOFF",
        "CRO_BOT_FOLLOWUP",
    }
)

STAGE_SCIENTIST_REVIEW_PCC = frozenset(
    {
        "AGENT_PROPOSAL_APPROVED",
        "AGENT_PROPOSAL_REJECTED",
        "DECISION_RECORDED",
        "SITE_LOCK_UPDATED",
        "COMPLIANCE_COSIGN_APPROVED",
        "TASK_DISPATCHED",
        "CITATION_VERIFIED",
    }
)

STAGE_KNOWLEDGEOS_INGEST_FREEZE = frozenset(
    {
        "ASSET_INGESTED",
        "SPACE_FROZEN",
        "SPACE_UNFROZEN",
        "OUTBOX_QUEUED",
        "OUTBOX_REPLAYED",
    }
)

SECURITY_EVENT_BUCKETS = {
    "PIPELINE_ACL_DENIED_403": "cross_pipeline_403",
    "SOD_WRITE_BLOCKED_403": "qa_sod_403",
    "CRO_ACCESS_DENIED_403": "external_cro_403",
    "COMPLIANCE_WRITE_BLOCKED_409": "frozen_write_409",
}

SECURITY_BUCKET_LABELS = {
    "cross_pipeline_403": "403 跨管线越权拦截",
    "qa_sod_403": "403 QA SoD 只读拦截",
    "external_cro_403": "403 外部 CRO 拦截",
    "frozen_write_409": "409 冻结期写入阻断",
    "other_security_events": "其他安全拦截事件",
}

EXPLICIT_SMILES_PATTERN = re.compile(
    r"(SMILES(?:/序列)?\s*[:：]\s*)([^\s，。；;\n]{10,})",
    re.IGNORECASE,
)
BARE_SMILES_PATTERN = re.compile(
    r"\b([CNOSPFIBrcnos0-9@+\-\[\]()=#/\\]{18,})\b"
)
STRUCTURE_FIELDS = frozenset(
    {
        "smiles",
        "smilesOrSeq",
        "smiles_or_seq",
        "molBlock",
        "mol_block",
        "sdf",
        "inchi",
        "scaffoldSummary",
        "scaffold_summary",
        "sarDeltaSummary",
        "sar_delta_summary",
    }
)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_inspector_role(role: str | None) -> str:
    if not role:
        return "regulator_readonly"
    key = role.strip().lower()
    return ROLE_ALIASES.get(key, "regulator_readonly")


def redact_sensitive_smiles(
    text: str,
    molecule_ids: list[str] | None = None,
) -> tuple[str, bool]:
    """Mirror NexPharma `redactSensitiveSmiles` deterministic redaction."""
    if not text:
        return text, False
    mol_tag = (molecule_ids[0] if molecule_ids else "") or "CANDIDATE"
    had_sensitive = False

    def _replace_explicit(match: re.Match[str]) -> str:
        nonlocal had_sensitive
        had_sensitive = True
        prefix = match.group(1)
        raw_smiles = match.group(2)
        digest = sha256_hex(raw_smiles)[:10]
        return f"{prefix}CONFIDENTIAL_SMILES_REF::{mol_tag}:{digest}"

    out = EXPLICIT_SMILES_PATTERN.sub(_replace_explicit, text)

    def _replace_bare(match: re.Match[str]) -> str:
        nonlocal had_sensitive
        token = match.group(1)
        if token.startswith("CONFIDENTIAL_SMILES_REF") or not re.search(r"[()=\[\]#]", token):
            return token
        had_sensitive = True
        digest = sha256_hex(token)[:10]
        return f"CONFIDENTIAL_SMILES_REF::{mol_tag}:{digest}"

    out = BARE_SMILES_PATTERN.sub(_replace_bare, out)
    return out, had_sensitive


def compute_nexpharma_bundle_sha256(bundle: dict[str, Any]) -> str:
    """Compute exact bundleSha256 matching NexPharma `sha256Hex(JSON.stringify(bundleCore))`.

    JavaScript `JSON.stringify` preserves insertion order, omits whitespace, and does not
    escape Unicode characters.
    """
    bundle_core = {k: v for k, v in bundle.items() if k != "bundleSha256"}
    canonical_json = json.dumps(bundle_core, ensure_ascii=False, separators=(",", ":"))
    return sha256_hex(canonical_json)


def compute_audit_event_hash(event: dict[str, Any]) -> str:
    """Compute exact entryHash matching NexPharma `appendAudit` / `verifyAuditChain`."""
    canonical = "|".join(
        [
            str(event.get("prevHash", "")),
            str(event.get("eventId", "")),
            str(event.get("spaceId", "")),
            str(event.get("eventType", "")),
            str(event.get("httpStatus", "")),
            str(event.get("targetId", "")),
            str(event.get("summary", "")),
            str(event.get("timestamp", "")),
        ]
    )
    return sha256_hex(canonical)


def verify_gxp_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    """Verify GxP bundle integrity: bundleSha256, per-event entryHash, and prevHash chain."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(bundle, dict):
        return {
            "valid": False,
            "bundle_sha256_valid": False,
            "expected_bundle_sha256": "",
            "actual_bundle_sha256": "",
            "entry_hashes_valid": False,
            "chain_continuity_valid": False,
            "checked_event_count": 0,
            "tampered_event_ids": [],
            "chain_gap_event_ids": [],
            "errors": ["Bundle payload must be a JSON object."],
            "warnings": [],
        }

    actual_bundle_sha = str(bundle.get("bundleSha256") or "").strip()
    expected_bundle_sha = compute_nexpharma_bundle_sha256(bundle)
    bundle_sha_valid = bool(actual_bundle_sha) and hmac.compare_digest(
        actual_bundle_sha.lower(), expected_bundle_sha.lower()
    )
    if not actual_bundle_sha:
        errors.append("Missing bundleSha256 field in GxP bundle.")
    elif not bundle_sha_valid:
        errors.append(
            f"bundleSha256 mismatch: expected {expected_bundle_sha}, got {actual_bundle_sha}."
        )

    events = bundle.get("auditEvents")
    if not isinstance(events, list):
        errors.append("Missing or invalid auditEvents list.")
        events = []

    # NexPharma stores auditEvents newest-first; verify oldest -> newest.
    ordered = list(reversed(events))
    tampered_event_ids: list[str] = []
    chain_gap_event_ids: list[str] = []
    expected_prev = GENESIS_PREV_HASH
    is_space_filtered = bundle.get("space") is not None

    for idx, evt in enumerate(ordered):
        if not isinstance(evt, dict):
            tampered_event_ids.append(f"index:{idx}")
            continue
        ev_id = str(evt.get("eventId") or f"index:{idx}")
        expected_entry_hash = compute_audit_event_hash(evt)
        actual_entry_hash = str(evt.get("entryHash") or "")
        if not actual_entry_hash or not hmac.compare_digest(
            actual_entry_hash.lower(), expected_entry_hash.lower()
        ):
            tampered_event_ids.append(ev_id)

        actual_prev = str(evt.get("prevHash") or "")
        if actual_prev != expected_prev:
            chain_gap_event_ids.append(ev_id)
        expected_prev = actual_entry_hash

    entry_hashes_valid = len(tampered_event_ids) == 0
    if not entry_hashes_valid:
        errors.append(
            f"Event entryHash verification failed for {len(tampered_event_ids)} event(s): "
            + ", ".join(tampered_event_ids[:5])
        )

    chain_continuity_valid = len(chain_gap_event_ids) == 0
    if not chain_continuity_valid:
        if is_space_filtered and bundle.get("chainValid") is True:
            # In NexPharma, auditChain is global across spaces; filtering by spaceId
            # can skip interleaved events from other spaces while entryHash stays valid.
            warnings.append(
                "Space-filtered export has cross-space prevHash gap(s) at "
                + ", ".join(chain_gap_event_ids[:5])
                + " (expected when global auditChain contains interleaved events from other spaces; "
                "all per-event entryHash values and bundleSha256 remain verified)."
            )
        else:
            errors.append(
                f"Event prevHash chain continuity broken at {len(chain_gap_event_ids)} event(s): "
                + ", ".join(chain_gap_event_ids[:5])
            )

    if bundle.get("chainValid") is False:
        errors.append("Upstream bundle declared chainValid=false.")

    overall_valid = (
        bundle_sha_valid
        and entry_hashes_valid
        and (chain_continuity_valid or (is_space_filtered and bundle.get("chainValid") is True))
        and bundle.get("chainValid") is not False
    )

    return {
        "valid": overall_valid,
        "bundle_sha256_valid": bundle_sha_valid,
        "expected_bundle_sha256": expected_bundle_sha,
        "actual_bundle_sha256": actual_bundle_sha,
        "entry_hashes_valid": entry_hashes_valid,
        "chain_continuity_valid": chain_continuity_valid,
        "checked_event_count": len(ordered),
        "tampered_event_ids": tampered_event_ids,
        "chain_gap_event_ids": chain_gap_event_ids,
        "errors": errors,
        "warnings": warnings,
    }


def fetch_nexpharma_bundle(
    base_url: str,
    *,
    space_id: str = "SPC-KRAS-G12D",
    viewer_role: str = "QA 合规官",
    actor: str = "QA 只读核查官",
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Fetch a GxP compliance export bundle directly from NexPharma."""
    clean_base = base_url.rstrip("/")
    query = urllib.parse.urlencode({"spaceId": space_id}) if space_id else ""
    url = f"{clean_base}/api/knowledge/v2/audit/export" + (f"?{query}" if query else "")
    headers = {
        "Accept": "application/json",
        "X-KB-Actor": urllib.parse.quote(actor, safe=""),
        "X-OpenBot-Role": urllib.parse.quote(viewer_role, safe=""),
    }
    req = urllib.request.Request(url, method="GET", headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(10_000_000).decode("utf-8")
        return json.loads(raw)


def load_gxp_bundle_file(path: Path) -> dict[str, Any]:
    """Load a locally exported NexPharma GxP bundle JSON file."""
    return json.loads(path.read_text(encoding="utf-8"))


def _classify_timeline_stage(event: dict[str, Any]) -> str:
    ev_type = str(event.get("eventType") or "")
    http_status = int(event.get("httpStatus") or 0)
    if ev_type in SECURITY_EVENT_BUCKETS or http_status in (403, 409):
        return "SECURITY_INTERCEPTION"
    if ev_type in STAGE_OPENBOT_PROPOSAL:
        return "OPENBOT_PROPOSAL"
    if ev_type in STAGE_SCIENTIST_REVIEW_PCC:
        return "SCIENTIST_REVIEW_PCC"
    if ev_type in STAGE_KNOWLEDGEOS_INGEST_FREEZE:
        return "KNOWLEDGEOS_INGEST_FREEZE"
    return "OTHER"


def _extract_v21_trace(event: dict[str, Any]) -> dict[str, Any]:
    trace = event.get("v21Trace")
    return trace if isinstance(trace, dict) else {}


def correlate_trace_timelines(
    events: list[dict[str, Any]],
    *,
    trace_id: str = "",
    pipeline_code: str = "",
    candidate_id: str = "",
) -> list[dict[str, Any]]:
    """Correlate events by `trace_id` joined with global cross-repo keys into timelines."""
    # Order chronologically (oldest -> newest)
    ordered = list(reversed(events))
    grouped: dict[str, list[dict[str, Any]]] = {}

    for evt in ordered:
        v21 = _extract_v21_trace(evt)
        tid = str(v21.get("trace_id") or evt.get("traceId") or "uncorrelated").strip()
        grouped.setdefault(tid, []).append(evt)

    timelines: list[dict[str, Any]] = []
    q_trace = trace_id.strip().lower()
    q_pipe = pipeline_code.strip().lower()
    q_cand = candidate_id.strip().lower()

    for tid, group_events in grouped.items():
        keys: dict[str, Any] = {
            "trace_id": tid,
            "tenant_id": "",
            "pipeline_code": "",
            "candidate_id": "",
            "snap_id": "",
            "kb_snapshot_version": "",
            "model_version": "",
        }
        candidate_ids: list[str] = []
        snap_ids: list[str] = []
        kb_versions: list[str] = []
        model_versions: list[str] = []
        stages_seen: set[str] = set()
        actor_types_seen: set[str] = set()
        security_count = 0
        timeline_steps: list[dict[str, Any]] = []

        for evt in group_events:
            v21 = _extract_v21_trace(evt)
            stage = _classify_timeline_stage(evt)
            stages_seen.add(stage)
            if stage == "SECURITY_INTERCEPTION":
                security_count += 1

            tenant = str(v21.get("tenant_id") or "").strip()
            pipe = str(v21.get("pipeline_code") or evt.get("projectId") or "").strip()
            cand = str(v21.get("candidate_id") or "").strip()
            snap = str(v21.get("snap_id") or "").strip()
            kb_ver = str(v21.get("kb_snapshot_version") or "").strip()
            mod_ver = str(v21.get("model_version") or "").strip()
            actor_type = str(v21.get("actor_type") or "HUMAN").strip()
            actor_types_seen.add(actor_type)

            if tenant and not keys["tenant_id"]:
                keys["tenant_id"] = tenant
            if pipe and not keys["pipeline_code"]:
                keys["pipeline_code"] = pipe
            if cand and cand not in candidate_ids:
                candidate_ids.append(cand)
            if snap and snap not in snap_ids:
                snap_ids.append(snap)
            if kb_ver and kb_ver not in kb_versions:
                kb_versions.append(kb_ver)
            if mod_ver and mod_ver not in model_versions:
                model_versions.append(mod_ver)

            timeline_steps.append(
                {
                    "event_id": evt.get("eventId", ""),
                    "timestamp": evt.get("timestamp", ""),
                    "stage": stage,
                    "event_type": evt.get("eventType", ""),
                    "http_status": evt.get("httpStatus", 0),
                    "target_id": evt.get("targetId", ""),
                    "summary": evt.get("summary", ""),
                    "actor": evt.get("actor", ""),
                    "role": evt.get("role", ""),
                    "actor_type": actor_type,
                    "agent_id": v21.get("agent_id") or v21.get("agent") or "",
                    "signature_meaning": v21.get("signature_meaning") or "",
                    "policy_decision": v21.get("policy_decision") or "ALLOW",
                    "security_event_schema": v21.get("security_event_schema") or "",
                    "snap_id": snap,
                    "kb_snapshot_version": kb_ver,
                    "model_version": mod_ver,
                    "candidate_id": cand,
                    "entry_hash_prefix": str(evt.get("entryHash") or "")[:12],
                }
            )

        keys["candidate_id"] = candidate_ids[0] if candidate_ids else ""
        keys["snap_id"] = snap_ids[-1] if snap_ids else ""
        keys["kb_snapshot_version"] = kb_versions[-1] if kb_versions else ""
        keys["model_version"] = model_versions[-1] if model_versions else ""

        if q_trace and q_trace not in tid.lower():
            continue
        if q_pipe and q_pipe not in keys["pipeline_code"].lower():
            continue
        if q_cand and not any(q_cand in c.lower() for c in candidate_ids):
            continue

        has_proposal = "OPENBOT_PROPOSAL" in stages_seen
        has_review = "SCIENTIST_REVIEW_PCC" in stages_seen
        has_ingest_freeze = "KNOWLEDGEOS_INGEST_FREEZE" in stages_seen

        timelines.append(
            {
                "trace_id": tid,
                "global_keys": keys,
                "all_candidate_ids": candidate_ids,
                "all_snap_ids": snap_ids,
                "all_kb_snapshot_versions": kb_versions,
                "all_model_versions": model_versions,
                "event_count": len(timeline_steps),
                "security_interception_count": security_count,
                "actor_types": sorted(actor_types_seen),
                "started_at": timeline_steps[0]["timestamp"] if timeline_steps else "",
                "ended_at": timeline_steps[-1]["timestamp"] if timeline_steps else "",
                "stage_coverage": {
                    "openbot_proposal": has_proposal,
                    "scientist_review_pcc": has_review,
                    "knowledgeos_ingest_freeze": has_ingest_freeze,
                    "security_interception": "SECURITY_INTERCEPTION" in stages_seen,
                    "is_complete_e2e_chain": has_proposal and has_review and has_ingest_freeze,
                },
                "steps": timeline_steps,
            }
        )

    # Sort newest timeline first
    timelines.sort(key=lambda t: t.get("ended_at", ""), reverse=True)
    return timelines


def analyze_dual_track_actors(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize HUMAN vs HUMAN_CONFIRMED_AGENT vs SYSTEM, agent_id, and signature_meaning."""
    actor_type_counts: Counter[str] = Counter(
        {"HUMAN": 0, "HUMAN_CONFIRMED_AGENT": 0, "SYSTEM": 0}
    )
    agent_counts: Counter[str] = Counter()
    signature_records: list[dict[str, Any]] = []

    for evt in events:
        v21 = _extract_v21_trace(evt)
        actor_type = str(v21.get("actor_type") or "HUMAN").strip()
        actor_type_counts[actor_type] += 1
        agent_id = str(v21.get("agent_id") or v21.get("agent") or "").strip()
        if agent_id:
            agent_counts[agent_id] += 1
        sig_meaning = str(v21.get("signature_meaning") or "").strip()
        if sig_meaning:
            signature_records.append(
                {
                    "event_id": evt.get("eventId", ""),
                    "timestamp": evt.get("timestamp", ""),
                    "actor": evt.get("actor", ""),
                    "role": evt.get("role", ""),
                    "actor_type": actor_type,
                    "agent_id": agent_id,
                    "signature_meaning": sig_meaning,
                    "target_id": evt.get("targetId", ""),
                    "trace_id": v21.get("trace_id", ""),
                }
            )

    return {
        "counts_by_actor_type": dict(actor_type_counts),
        "counts_by_agent_id": dict(sorted(agent_counts.items())),
        "signed_event_count": len(signature_records),
        "signature_records": signature_records,
    }


def classify_security_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Highlight and categorize `ks_v7_security_event` interceptions into 4 buckets."""
    buckets: dict[str, list[dict[str, Any]]] = {
        "cross_pipeline_403": [],
        "qa_sod_403": [],
        "external_cro_403": [],
        "frozen_write_409": [],
        "other_security_events": [],
    }

    for evt in events:
        v21 = _extract_v21_trace(evt)
        ev_type = str(evt.get("eventType") or "")
        http_status = int(evt.get("httpStatus") or 0)
        is_security = (
            v21.get("security_event_schema") == "ks_v7_security_event"
            or http_status in (403, 409)
            or ev_type in SECURITY_EVENT_BUCKETS
        )
        if not is_security:
            continue

        bucket = SECURITY_EVENT_BUCKETS.get(ev_type, "other_security_events")
        item = {
            "event_id": evt.get("eventId", ""),
            "timestamp": evt.get("timestamp", ""),
            "bucket": bucket,
            "bucket_label": SECURITY_BUCKET_LABELS[bucket],
            "event_type": ev_type,
            "http_status": http_status,
            "policy_decision": v21.get("policy_decision", ""),
            "security_event_schema": v21.get("security_event_schema", "ks_v7_security_event"),
            "space_id": evt.get("spaceId", ""),
            "pipeline_code": v21.get("pipeline_code", ""),
            "actor": evt.get("actor", ""),
            "role": evt.get("role", ""),
            "actor_type": v21.get("actor_type", "HUMAN"),
            "agent_id": v21.get("agent_id") or v21.get("agent") or "",
            "target_id": evt.get("targetId", ""),
            "summary": evt.get("summary", ""),
            "trace_id": v21.get("trace_id", ""),
            "request_id": v21.get("request_id", ""),
        }
        buckets[bucket].append(item)

    counts = {k: len(v) for k, v in buckets.items()}
    highlighted = [
        item
        for key in (
            "frozen_write_409",
            "cross_pipeline_403",
            "qa_sod_403",
            "external_cro_403",
            "other_security_events",
        )
        for item in buckets[key]
    ]
    return {
        "total_security_events": len(highlighted),
        "counts": counts,
        "labels": dict(SECURITY_BUCKET_LABELS),
        "buckets": buckets,
        "highlighted_events": highlighted,
    }


def apply_role_redaction(
    bundle: dict[str, Any],
    inspector_role: str = "regulator_readonly",
) -> dict[str, Any]:
    """Apply role-based CONFIDENTIAL_IP structure/SMILES redaction without mutating input."""
    norm_role = normalize_inspector_role(inspector_role)
    cloned = copy.deepcopy(bundle)
    redacted_asset_count = 0
    smiles_redactions_applied = 0

    assets = cloned.get("assets") if isinstance(cloned.get("assets"), list) else []
    projected_assets: list[dict[str, Any]] = []

    for asset in assets:
        if not isinstance(asset, dict):
            continue
        item = _pharma_v12.sanitize_value(asset)
        ip_class = str(item.get("ipClassification") or "INTERNAL")
        is_confidential = ip_class == "CONFIDENTIAL_IP"
        mol_ids = item.get("moleculeIds") if isinstance(item.get("moleculeIds"), list) else []

        if is_confidential:
            if norm_role == "external_cro":
                item["title"] = "[CONFIDENTIAL_IP REDACTED]"
                for text_field in ("excerpt", "fullText"):
                    if text_field in item and item[text_field]:
                        item[text_field] = "[CONFIDENTIAL_IP_STRUCTURE_REDACTED]"
                for struct_field in STRUCTURE_FIELDS:
                    if struct_field in item and item[struct_field]:
                        item[struct_field] = "[CONFIDENTIAL_IP_STRUCTURE_REDACTED]"
                item["smilesRedacted"] = True
                item["redaction_level"] = "FULL_CRO_MASK"
                redacted_asset_count += 1
            elif norm_role == "regulator_readonly":
                # Regulatory inspectors see full GxP provenance & titles,
                # while raw unpatented SMILES/structure fields are masked.
                structure_masked = False
                for struct_field in STRUCTURE_FIELDS:
                    if struct_field in item and item[struct_field]:
                        item[struct_field] = "[CONFIDENTIAL_IP_STRUCTURE_REDACTED]"
                        structure_masked = True
                for text_field in ("title", "excerpt", "fullText"):
                    if isinstance(item.get(text_field), str) and item[text_field]:
                        redacted_txt, had_smiles = redact_sensitive_smiles(
                            item[text_field], mol_ids
                        )
                        if had_smiles:
                            item[text_field] = redacted_txt
                            smiles_redactions_applied += 1
                            structure_masked = True
                if structure_masked:
                    item["smilesRedacted"] = True
                    redacted_asset_count += 1
                item["redaction_level"] = "REGULATOR_STRUCTURE_REDACTED"
            else:
                # qa_compliance: internal QA compliance officer view (credentials/PII stripped,
                # IP metadata preserved; raw SMILES redacted only if already redacted upstream).
                item["redaction_level"] = "INTERNAL_QA_FULL_METADATA"
        else:
            item["redaction_level"] = "STANDARD_NON_IP"

        projected_assets.append(item)

    events = cloned.get("auditEvents") if isinstance(cloned.get("auditEvents"), list) else []
    projected_events: list[dict[str, Any]] = []
    for evt in events:
        if not isinstance(evt, dict):
            continue
        clean_evt = _pharma_v12.sanitize_value(evt)
        if norm_role in ("regulator_readonly", "external_cro") and isinstance(
            clean_evt.get("summary"), str
        ):
            mol_hint = []
            v21 = _extract_v21_trace(clean_evt)
            if v21.get("candidate_id"):
                mol_hint = [str(v21["candidate_id"])]
            redacted_sum, had_smiles = redact_sensitive_smiles(clean_evt["summary"], mol_hint)
            if had_smiles:
                clean_evt["summary"] = redacted_sum
                smiles_redactions_applied += 1
        projected_events.append(clean_evt)

    cloned["assets"] = projected_assets
    cloned["auditEvents"] = projected_events
    cloned["_redaction_meta"] = {
        "inspector_role": norm_role,
        "inspector_role_label": VALID_INSPECTOR_ROLES[norm_role],
        "confidential_ip_assets_redacted": redacted_asset_count,
        "smiles_patterns_redacted": smiles_redactions_applied,
    }
    return cloned


def build_inspection_report(
    bundle: dict[str, Any],
    *,
    inspector_role: str = "regulator_readonly",
    trace_id: str = "",
    pipeline_code: str = "",
    candidate_id: str = "",
    source: str = "local",
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Verify raw bundle first, then apply role redaction and build full inspection view."""
    ts = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    norm_role = normalize_inspector_role(inspector_role)

    # 1. Verify integrity strictly on the raw unmodified bundle
    integrity = verify_gxp_bundle(bundle)

    # 2. Apply role-based CONFIDENTIAL_IP redaction & PII sanitization
    projected = apply_role_redaction(bundle, norm_role)
    events = projected.get("auditEvents") or []
    assets = projected.get("assets") or []

    # 3. Correlate cross-repo timelines, dual-track actors, and ks_v7_security_event
    timelines = correlate_trace_timelines(
        events,
        trace_id=trace_id,
        pipeline_code=pipeline_code,
        candidate_id=candidate_id,
    )
    dual_track = analyze_dual_track_actors(events)
    security = classify_security_events(events)

    core = {
        "module": "nexpharma-gxp-inspector",
        "inspector_version": INSPECTOR_VERSION,
        "access_mode": "READ_ONLY_SOD",
        "generated_at": ts,
        "source": source,
        "inspector_role": norm_role,
        "inspector_role_label": VALID_INSPECTOR_ROLES[norm_role],
        "bundle_meta": {
            "schemaVersion": bundle.get("schemaVersion", ""),
            "tenantId": bundle.get("tenantId", ""),
            "exportedAt": bundle.get("exportedAt", ""),
            "viewerRole": bundle.get("viewerRole", ""),
            "space": _pharma_v12.sanitize_value(bundle.get("space")),
            "securitySummary": _pharma_v12.sanitize_value(bundle.get("securitySummary") or {}),
        },
        "integrity": integrity,
        "redaction": projected.get("_redaction_meta", {}),
        "filters": {
            "trace_id": trace_id,
            "pipeline_code": pipeline_code,
            "candidate_id": candidate_id,
        },
        "dual_track_actors": dual_track,
        "security_events": security,
        "timelines": timelines,
        "assets": assets,
    }
    report_sha = sha256_hex(
        json.dumps(core, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    )
    core["inspection_report_sha256"] = report_sha
    return core


def export_inspection_csv(report: dict[str, Any]) -> str:
    """Export correlated timelines and security events as sanitized CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "trace_id",
            "tenant_id",
            "pipeline_code",
            "candidate_id",
            "snap_id",
            "kb_snapshot_version",
            "model_version",
            "timestamp",
            "stage",
            "event_id",
            "event_type",
            "http_status",
            "actor",
            "role",
            "actor_type",
            "agent_id",
            "signature_meaning",
            "policy_decision",
            "security_event_schema",
            "summary",
            "bundle_sha256_valid",
        ]
    )
    valid = bool((report.get("integrity") or {}).get("valid"))
    for tl in report.get("timelines") or []:
        gk = tl.get("global_keys") or {}
        for step in tl.get("steps") or []:
            writer.writerow(
                [
                    tl.get("trace_id", ""),
                    gk.get("tenant_id", ""),
                    gk.get("pipeline_code", ""),
                    step.get("candidate_id") or gk.get("candidate_id", ""),
                    step.get("snap_id") or gk.get("snap_id", ""),
                    step.get("kb_snapshot_version") or gk.get("kb_snapshot_version", ""),
                    step.get("model_version") or gk.get("model_version", ""),
                    step.get("timestamp", ""),
                    step.get("stage", ""),
                    step.get("event_id", ""),
                    step.get("event_type", ""),
                    step.get("http_status", ""),
                    step.get("actor", ""),
                    step.get("role", ""),
                    step.get("actor_type", ""),
                    step.get("agent_id", ""),
                    step.get("signature_meaning", ""),
                    step.get("policy_decision", ""),
                    step.get("security_event_schema", ""),
                    step.get("summary", ""),
                    valid,
                ]
            )
    return buf.getvalue()


def build_signed_event(
    *,
    prev_hash: str,
    event_id: str,
    space_id: str,
    project_id: str,
    actor: str,
    role: str,
    event_type: str,
    http_status: int,
    target_id: str,
    summary: str,
    snapshot_ref: str,
    timestamp: str,
    v21_trace: dict[str, Any],
) -> dict[str, Any]:
    """Helper to construct a valid hash-chained NexPharma audit event."""
    evt: dict[str, Any] = {
        "eventId": event_id,
        "spaceId": space_id,
        "projectId": project_id,
        "actor": actor,
        "role": role,
        "eventType": event_type,
        "httpStatus": http_status,
        "targetId": target_id,
        "summary": summary,
        "snapshotRef": snapshot_ref,
        "timestamp": timestamp,
        "prevHash": prev_hash,
        "entryHash": "",
        "v21Trace": v21_trace,
    }
    evt["entryHash"] = compute_audit_event_hash(evt)
    return evt


def build_builtin_sample_bundle() -> dict[str, Any]:
    """Build a cryptographically valid SPC-KRAS-G12D GxP demo bundle for offline review."""
    chain: list[dict[str, Any]] = []
    prev = GENESIS_PREV_HASH

    def _add(
        event_id: str,
        actor: str,
        role: str,
        event_type: str,
        http_status: int,
        target_id: str,
        summary: str,
        snapshot_ref: str,
        timestamp: str,
        v21_trace: dict[str, Any],
    ) -> None:
        nonlocal prev
        evt = build_signed_event(
            prev_hash=prev,
            event_id=event_id,
            space_id="SPC-KRAS-G12D",
            project_id="PRJ-KRAS-G12D",
            actor=actor,
            role=role,
            event_type=event_type,
            http_status=http_status,
            target_id=target_id,
            summary=summary,
            snapshot_ref=snapshot_ref,
            timestamp=timestamp,
            v21_trace=v21_trace,
        )
        prev = evt["entryHash"]
        chain.insert(0, evt)  # newest-first, matching NexPharma

    # E2E trace: OpenBot proposal -> Scientist review / PCC lock -> KnowledgeOS ingest & :freeze
    e2e_trace = "trc_kras_pcc_20261204"
    _add(
        "EVT-DEMO-001",
        "OpenBot 转化医学副驾",
        "OpenBot Bot",
        "AGENT_PROPOSAL_SUBMITTED",
        201,
        "PROP-2026-108",
        "OpenBot 提出 MF-108 PCC 锁定前 FTO 与 hERG 门控就绪提案",
        "SNAP-R3-1129 · v1.4",
        "2026-12-04 09:00:00",
        {
            "tenant_id": "pharma-demo-tenant",
            "space_id": "SPC-KRAS-G12D",
            "pipeline_code": "PRJ-KRAS-G12D",
            "candidate_id": "MF-108",
            "snap_id": "SNAP-R3-1129",
            "kb_snapshot_version": "kb-v7.5",
            "model_version": "NexDock-3D-v1.4",
            "trace_id": e2e_trace,
            "actor": "OpenBot 转化医学副驾",
            "actor_type": "HUMAN_CONFIRMED_AGENT",
            "agent": "openbot-pcc-copilot",
            "agent_id": "openbot-pcc-copilot",
            "purpose": "agent_proposal_submit",
            "request_id": "req_demo_001",
            "policy_decision": "ALLOW",
        },
    )
    _add(
        "EVT-DEMO-002",
        "陈明远 博士",
        "项目负责人",
        "AGENT_PROPOSAL_APPROVED",
        200,
        "PROP-2026-108",
        "科学家复核批准 MF-108 PCC 锁定提案并完成电子签核",
        "SNAP-R3-1129 · v1.4",
        "2026-12-04 09:05:00",
        {
            "tenant_id": "pharma-demo-tenant",
            "space_id": "SPC-KRAS-G12D",
            "pipeline_code": "PRJ-KRAS-G12D",
            "candidate_id": "MF-108",
            "snap_id": "SNAP-R3-1129",
            "kb_snapshot_version": "kb-v7.5",
            "model_version": "NexDock-3D-v1.4",
            "trace_id": e2e_trace,
            "actor": "陈明远 博士",
            "actor_type": "HUMAN",
            "agent": "nexpharma-workbench",
            "agent_id": "nexpharma-workbench",
            "signature_meaning": "批准 PCC 候选分子锁定（21 CFR Part 11）",
            "purpose": "pcc_decision_review",
            "request_id": "req_demo_002",
            "policy_decision": "ALLOW",
        },
    )
    _add(
        "EVT-DEMO-003",
        "陈明远 博士",
        "项目负责人",
        "ASSET_INGESTED",
        201,
        "MF-108",
        "MF-108 PCC 决策快照入库 KnowledgeOS（SMILES: CC1=C(F)C=C(C2=NC=NC3=C2CCN(C)C3)C=C1）",
        "SNAP-R3-1129 · v1.4",
        "2026-12-04 09:06:30",
        {
            "tenant_id": "pharma-demo-tenant",
            "space_id": "SPC-KRAS-G12D",
            "pipeline_code": "PRJ-KRAS-G12D",
            "candidate_id": "MF-108",
            "snap_id": "SNAP-R3-1129",
            "kb_snapshot_version": "kb-v7.6",
            "model_version": "NexDock-3D-v1.4",
            "trace_id": e2e_trace,
            "actor": "陈明远 博士",
            "actor_type": "HUMAN",
            "agent": "nexpharma-workbench",
            "agent_id": "nexpharma-workbench",
            "signature_meaning": "PCC 证据归档入库",
            "purpose": "pharma_rd_governance",
            "request_id": "req_demo_003",
            "policy_decision": "ALLOW",
        },
    )
    _add(
        "EVT-DEMO-004",
        "陈明远 博士",
        "项目负责人",
        "SPACE_FROZEN",
        200,
        "SPC-KRAS-G12D",
        "触发 SPC-KRAS-G12D 申报期只读冻结 (:freeze)",
        "SNAP-R3-1129 · FROZEN",
        "2026-12-04 09:10:00",
        {
            "tenant_id": "pharma-demo-tenant",
            "space_id": "SPC-KRAS-G12D",
            "pipeline_code": "PRJ-KRAS-G12D",
            "candidate_id": "MF-108",
            "snap_id": "SNAP-R3-1129",
            "kb_snapshot_version": "kb-v7.6",
            "model_version": "NexDock-3D-v1.4",
            "trace_id": e2e_trace,
            "actor": "陈明远 博士",
            "actor_type": "HUMAN",
            "agent": "nexpharma-workbench",
            "agent_id": "nexpharma-workbench",
            "signature_meaning": "IND 申报窗口合规冻结",
            "purpose": "compliance_freeze",
            "request_id": "req_demo_004",
            "policy_decision": "ALLOW",
        },
    )
    # 4 security interception events (409 frozen, 403 cross-pipeline, 403 QA SoD, 403 CRO)
    _add(
        "EVT-DEMO-005",
        "李思源 博士",
        "药物化学",
        "COMPLIANCE_WRITE_BLOCKED_409",
        409,
        "MF-108",
        "协议级 409 拦截：空间 SPC-KRAS-G12D 已处于合规冻结态，已阻断写入",
        "SPC-KRAS-G12D · FROZEN-409",
        "2026-12-04 09:12:00",
        {
            "tenant_id": "pharma-demo-tenant",
            "space_id": "SPC-KRAS-G12D",
            "pipeline_code": "PRJ-KRAS-G12D",
            "candidate_id": "MF-108",
            "snap_id": "SPC-KRAS-G12D",
            "kb_snapshot_version": "kb-v7.6",
            "trace_id": e2e_trace,
            "actor": "李思源 博士",
            "actor_type": "HUMAN",
            "agent": "nexpharma-workbench",
            "agent_id": "nexpharma-workbench",
            "purpose": "pharma_rd_governance",
            "request_id": "req_demo_005",
            "policy_decision": "DENY_FROZEN_409",
            "security_event_schema": "ks_v7_security_event",
        },
    )
    _add(
        "EVT-DEMO-006",
        "周明哲",
        "药物化学",
        "PIPELINE_ACL_DENIED_403",
        403,
        "SPC-TYK2-JH2",
        "跨管线越权 403 拦截：仅授权 PRJ-KRAS-G12D，禁止访问 SPC-TYK2-JH2",
        "ACL-DENY-403",
        "2026-12-04 09:14:00",
        {
            "tenant_id": "pharma-demo-tenant",
            "space_id": "SPC-KRAS-G12D",
            "pipeline_code": "PRJ-KRAS-G12D",
            "snap_id": "ACL-DENY-403",
            "kb_snapshot_version": "kb-v7.6",
            "trace_id": "trc_sec_acl_403",
            "actor": "周明哲",
            "actor_type": "HUMAN",
            "agent": "nexpharma-workbench",
            "agent_id": "nexpharma-workbench",
            "purpose": "pipeline_acl_enforcement",
            "request_id": "req_demo_006",
            "policy_decision": "DENY_AUTH_403",
            "security_event_schema": "ks_v7_security_event",
        },
    )
    _add(
        "EVT-DEMO-007",
        "林清扬",
        "QA 合规官",
        "SOD_WRITE_BLOCKED_403",
        403,
        "MF-108",
        "QA 合规官只读职责分离（SoD）403 拦截：禁止提交研发资产写入",
        "SOD-DENY-403",
        "2026-12-04 09:15:00",
        {
            "tenant_id": "pharma-demo-tenant",
            "space_id": "SPC-KRAS-G12D",
            "pipeline_code": "PRJ-KRAS-G12D",
            "candidate_id": "MF-108",
            "snap_id": "SOD-DENY-403",
            "kb_snapshot_version": "kb-v7.6",
            "trace_id": "trc_sec_sod_403",
            "actor": "林清扬",
            "actor_type": "HUMAN",
            "agent": "nexpharma-workbench",
            "agent_id": "nexpharma-workbench",
            "purpose": "sod_enforcement",
            "request_id": "req_demo_007",
            "policy_decision": "DENY_AUTH_403",
            "security_event_schema": "ks_v7_security_event",
        },
    )
    _add(
        "EVT-DEMO-008",
        "WuXi-Bio-09",
        "外部 CRO",
        "CRO_ACCESS_DENIED_403",
        403,
        "SPC-KRAS-G12D",
        "外部 CRO 硬隔离 403 拦截：禁止外部合作方查询内部知识资产",
        "CRO-DENY-403",
        "2026-12-04 09:16:00",
        {
            "tenant_id": "pharma-demo-tenant",
            "space_id": "SPC-KRAS-G12D",
            "pipeline_code": "PRJ-KRAS-G12D",
            "snap_id": "CRO-DENY-403",
            "kb_snapshot_version": "kb-v7.6",
            "trace_id": "trc_sec_cro_403",
            "actor": "WuXi-Bio-09",
            "actor_type": "HUMAN",
            "agent": "nexpharma-workbench",
            "agent_id": "nexpharma-workbench",
            "purpose": "cro_isolation",
            "request_id": "req_demo_008",
            "policy_decision": "DENY_AUTH_403",
            "security_event_schema": "ks_v7_security_event",
        },
    )
    _add(
        "EVT-DEMO-009",
        "KnowledgeOS Outbox Worker",
        "SYSTEM",
        "OUTBOX_REPLAYED",
        200,
        "SPC-KRAS-G12D",
        "断网恢复 Outbox 幂等重放完成（0 丢单、0 重复审计）",
        "OUTBOX-REPLAY-001",
        "2026-12-04 09:18:00",
        {
            "tenant_id": "pharma-demo-tenant",
            "space_id": "SPC-KRAS-G12D",
            "pipeline_code": "PRJ-KRAS-G12D",
            "snap_id": "OUTBOX-REPLAY-001",
            "kb_snapshot_version": "kb-v7.6",
            "trace_id": e2e_trace,
            "actor": "KnowledgeOS Outbox Worker",
            "actor_type": "SYSTEM",
            "agent": "nexpharma-outbox-replayer",
            "agent_id": "nexpharma-outbox-replayer",
            "purpose": "outbox_replay",
            "request_id": "req_demo_009",
            "policy_decision": "ALLOW",
        },
    )

    assets = [
        {
            "docId": "DOC-PCC-MF108-01",
            "version": "v1.0",
            "category": "DMTA 决策快照",
            "title": "MF-108 PCC 锁定决策与未公开螺环母核记录",
            "moleculeIds": ["MF-108"],
            "ipClassification": "CONFIDENTIAL_IP",
            "llmChannelPolicy": "PRIVATE_VPC_ONLY",
            "smilesRedacted": False,
            "smilesOrSeq": "CC1=C(F)C=C(C2=NC=NC3=C2CCN(C)C3)C=C1",
            "excerpt": "MF-108 核心结构 SMILES: CC1=C(F)C=C(C2=NC=NC3=C2CCN(C)C3)C=C1，AsPC-1 IC50=1.8 nM。",
            "uri": "kb://org/pharma-demo-tenant/doc/DOC-PCC-MF108-01@v1.0#chunk=chunk-01",
            "sha256": sha256_hex("DOC-PCC-MF108-01:v1.0:chunk-01"),
            "snapshotRef": "SNAP-R3-1129",
            "createdAt": "2026-12-04 09:06:30",
        },
        {
            "docId": "DOC-SOP-HERG-004",
            "version": "v3.0",
            "category": "内部 SOP",
            "title": "SOP-TOX-004：PCC 锁定前 hERG 膜片钳与代谢稳定性门控准则",
            "moleculeIds": ["MF-108", "MF-097"],
            "ipClassification": "INTERNAL",
            "llmChannelPolicy": "STANDARD",
            "smilesRedacted": False,
            "excerpt": "CHO-hERG IC50 > 10 μM 且人肝微粒体 t1/2 > 45 min。",
            "uri": "kb://org/pharma-demo-tenant/doc/DOC-SOP-HERG-004@v3.0#chunk=sec-4-2",
            "sha256": sha256_hex("DOC-SOP-HERG-004:v3.0:sec-4-2"),
            "snapshotRef": "SOP-TOX-004-V3",
            "createdAt": "2026-11-18 09:15:00",
        },
    ]

    bundle_core = {
        "schemaVersion": "KnowledgeOS-GxP-SoD-Export/v2.2",
        "tenantId": "pharma-demo-tenant",
        "exportedAt": "2026-12-04 09:20:00",
        "viewerRole": "QA 合规官",
        "ipRedactionApplied": False,
        "space": {
            "spaceId": "SPC-KRAS-G12D",
            "projectId": "PRJ-KRAS-G12D",
            "pipelineCode": "PRJ-KRAS-G12D",
            "name": "PRJ-KRAS-G12D · KRAS G12D 抑制剂",
            "frozen": True,
            "freezeReason": "PCC 候选化合物锁定并进入 IND 申报窗口",
        },
        "chainValid": True,
        "securitySummary": {
            "totalAuditEvents": len(chain),
            "governedAssetCount": len(assets),
            "blocked409Count": 1,
            "blocked403Count": 3,
            "citationVerifyCount": 0,
            "confidentialIpAssetCount": 1,
        },
        "assets": assets,
        "auditEvents": chain,
    }
    return {
        **bundle_core,
        "bundleSha256": compute_nexpharma_bundle_sha256(bundle_core),
    }


def nexpharma_base_url() -> str:
    return os.environ.get("NEXPHARMA_BASE_URL", "").strip().rstrip("/")
