"""Ops Console V1.2: Pharma Compliance & QA SoD Read-Only Overview Module.

Strictly read-only (Separation of Duties / SoD):
- No mutation endpoints, no freeze/unfreeze actions, no service restarts.
- Aggregates pipeline space metadata, compliance_freeze inventory,
  SPACE_COMPLIANCE_FROZEN & cross-department denial counts.
- Exports sanitized JSON and CSV evidence packs with zero PII/credentials.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any

SENSITIVE_KEY_PATTERN = re.compile(
    r"(token|secret|password|passwd|authorization|cookie|dsn|api_key|apikey|"
    r"credential|private_key|email|phone|mobile|ssn|id_card|bearer)",
    re.IGNORECASE,
)

EMAIL_VALUE_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

CROSS_DEPT_REASON_CODES = frozenset(
    {
        "AGENT_SPACE_CEILING",
        "TENANT_MISMATCH",
        "PERSONAL_OWNER_BOUNDARY",
        "CROSS_DEPT_DENIED",
        "DEPARTMENT_MISMATCH",
    }
)


def sanitize_value(value: Any, key_hint: str = "") -> Any:
    """Recursively strip/redact any PII or credential-bearing fields."""
    if key_hint and SENSITIVE_KEY_PATTERN.search(key_hint):
        return "[REDACTED]"
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            ks = str(k)
            if SENSITIVE_KEY_PATTERN.search(ks):
                cleaned[ks] = "[REDACTED]"
            else:
                cleaned[ks] = sanitize_value(v, ks)
        return cleaned
    if isinstance(value, list):
        return [sanitize_value(item) for item in value]
    if isinstance(value, str):
        return EMAIL_VALUE_PATTERN.sub("[REDACTED_EMAIL]", value)
    return value


def build_pharma_compliance_overview(
    spaces: list[dict[str, Any]],
    security_events: list[dict[str, Any]],
    *,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Build a read-only SoD compliance overview for pharma pipelines."""
    ts = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    sanitized_spaces: list[dict[str, Any]] = []
    frozen_list: list[dict[str, Any]] = []
    for sp in spaces:
        clean_sp = sanitize_value(
            {
                "space_id": sp.get("space_id", ""),
                "stage": sp.get("stage") or (sp.get("metadata") or {}).get("stage", "unspecified"),
                "name": sp.get("name", ""),
                "space_type": sp.get("space_type", ""),
                "visibility": sp.get("visibility", ""),
                "owner_department_id": sp.get("owner_department_id", ""),
                "compliance_freeze": bool(sp.get("compliance_freeze", False)),
                "frozen_reason": sp.get("frozen_reason", ""),
                "frozen_at": sp.get("frozen_at", ""),
                "policy_generation": sp.get("policy_generation", 1),
                "readonly_sod": True,
            }
        )
        sanitized_spaces.append(clean_sp)
        if clean_sp["compliance_freeze"]:
            frozen_list.append(
                {
                    "space_id": clean_sp["space_id"],
                    "stage": clean_sp["stage"],
                    "owner_department_id": clean_sp["owner_department_id"],
                    "frozen_reason": clean_sp["frozen_reason"] or "GxP_COMPLIANCE_HOLD",
                    "frozen_at": clean_sp["frozen_at"],
                }
            )

    reason_counts: Counter[str] = Counter()
    frozen_block_events: list[dict[str, Any]] = []
    cross_dept_denials = 0
    frozen_denials = 0

    for ev in security_events:
        detail = ev.get("detail")
        if isinstance(detail, str):
            try:
                detail = json.loads(detail)
            except json.JSONDecodeError:
                detail = {"raw": detail}
        if not isinstance(detail, dict):
            detail = {}

        reason = str(detail.get("reason_code") or ev.get("reason_code") or "").strip()
        decision = str(detail.get("decision") or ev.get("decision") or "").strip().upper()
        http_status = int(detail.get("http_status") or ev.get("http_status") or 0)

        is_deny = decision in {"PERMISSION_DENIED", "DENY", "BLOCKED"} or http_status == 403
        if reason:
            reason_counts[reason] += 1
        if reason == "SPACE_COMPLIANCE_FROZEN":
            frozen_denials += 1
            frozen_block_events.append(
                sanitize_value(
                    {
                        "trace_id": detail.get("trace_id", ""),
                        "request_id": detail.get("request_id", ""),
                        "path": detail.get("path", ""),
                        "method": detail.get("method", ""),
                        "reason_code": reason,
                        "http_status": http_status or 403,
                    }
                )
            )
        if is_deny and reason in CROSS_DEPT_REASON_CODES:
            cross_dept_denials += 1

    core = {
        "module": "pharma-compliance-overview",
        "console_version": "1.2",
        "access_mode": "READ_ONLY_SOD",
        "generated_at": ts,
        "summary": {
            "total_spaces": len(sanitized_spaces),
            "frozen_spaces_count": len(frozen_list),
            "space_compliance_frozen_denials": frozen_denials,
            "cross_department_denials": cross_dept_denials,
            "reason_code_counts": dict(sorted(reason_counts.items())),
        },
        "spaces": sanitized_spaces,
        "compliance_freeze_inventory": frozen_list,
        "frozen_interception_samples": frozen_block_events[:20],
    }
    sha = hashlib.sha256(
        json.dumps(core, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    core["evidence_sha256"] = sha
    return core


def export_evidence_json(overview: dict[str, Any]) -> str:
    clean = sanitize_value(overview)
    return json.dumps(clean, ensure_ascii=False, indent=2) + "\n"


def export_evidence_csv(overview: dict[str, Any]) -> str:
    clean = sanitize_value(overview)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "record_type",
            "space_id",
            "stage",
            "space_type",
            "visibility",
            "owner_department_id",
            "compliance_freeze",
            "frozen_reason",
            "reason_code",
            "count",
            "evidence_sha256",
        ]
    )
    sha = clean.get("evidence_sha256", "")
    for sp in clean.get("spaces", []):
        writer.writerow(
            [
                "SPACE",
                sp.get("space_id", ""),
                sp.get("stage", ""),
                sp.get("space_type", ""),
                sp.get("visibility", ""),
                sp.get("owner_department_id", ""),
                sp.get("compliance_freeze", False),
                sp.get("frozen_reason", ""),
                "",
                "",
                sha,
            ]
        )
    for rc, cnt in (clean.get("summary", {}).get("reason_code_counts") or {}).items():
        writer.writerow(["DENIAL_STAT", "", "", "", "", "", "", "", rc, cnt, sha])
    return buf.getvalue()
