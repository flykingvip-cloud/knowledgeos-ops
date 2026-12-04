#!/usr/bin/env python3
"""API-First Pharma 5-Space Blueprint Provisioner & Verifier (Sync-V23-1).

Zero direct SQL. Communicates strictly via knowledge-sdk /v2/spaces HTTP API.
Refuses official Staging ports (18210, 18220, 55432, 16333) and non-loopback
production targets unless explicitly authorized.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BLUEPRINT_VERSION = "v23-pharma-5space-wave1"
FORBIDDEN_PORTS = frozenset({18210, 18220, 55432, 16333})


@dataclass(frozen=True)
class SpaceBlueprintSpec:
    stage: str
    space_id_suffix: str
    display_name: str
    space_type: str
    visibility: str
    department_id: str
    confidentiality_tier: str
    indication: str
    compliance_freeze: bool = False
    description: str = ""


STANDARD_5_SPACES: tuple[SpaceBlueprintSpec, ...] = (
    SpaceBlueprintSpec(
        stage="target_discovery",
        space_id_suffix="target_discovery",
        display_name="靶点发现与文献调研空间 (Target Discovery)",
        space_type="department",
        visibility="team",
        department_id="dept_pharma_target_discovery",
        confidentiality_tier="internal",
        indication="Oncology Target Discovery Blueprint",
        description="Synthetic blueprint space for target discovery and literature synthesis.",
    ),
    SpaceBlueprintSpec(
        stage="preclinical",
        space_id_suffix="preclinical",
        display_name="临床前研究空间 (Preclinical / IND-Enabling)",
        space_type="department",
        visibility="team",
        department_id="dept_pharma_preclinical",
        confidentiality_tier="confidential",
        indication="Oncology Preclinical Blueprint",
        description="Synthetic blueprint space for preclinical pharmacology, DMPK, and toxicology.",
    ),
    SpaceBlueprintSpec(
        stage="cmc",
        space_id_suffix="cmc",
        display_name="药学与工艺控制空间 (CMC)",
        space_type="department",
        visibility="team",
        department_id="dept_pharma_cmc",
        confidentiality_tier="confidential",
        indication="Oncology CMC Blueprint",
        description="Synthetic blueprint space for confidential CMC process and analytical controls.",
    ),
    SpaceBlueprintSpec(
        stage="ind_nda",
        space_id_suffix="ind_nda",
        display_name="注册申报资料空间 (IND / NDA)",
        space_type="department",
        visibility="team",
        department_id="dept_pharma_ind_nda",
        confidentiality_tier="restricted_gxp",
        indication="Oncology IND/NDA Regulatory Blueprint",
        description="Synthetic blueprint space for eCTD / IND / NDA regulatory submissions.",
    ),
    SpaceBlueprintSpec(
        stage="qa_gxp",
        space_id_suffix="qa_gxp",
        display_name="质量审计与合规归档空间 (QA / GxP)",
        space_type="department",
        visibility="team",
        department_id="dept_pharma_qa_gxp",
        confidentiality_tier="restricted_gxp",
        indication="GxP Quality & Compliance Blueprint",
        description="Read-only SoD blueprint space for QA/GxP compliance audit and frozen records.",
    ),
)


def validate_base_url(base_url: str) -> str:
    parsed = urllib.parse.urlparse(base_url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise SystemExit(f"Invalid --base-url: {base_url}")
    if parsed.port in FORBIDDEN_PORTS:
        raise SystemExit(
            f"Refusing target port {parsed.port}: official Staging ports {sorted(FORBIDDEN_PORTS)} are hard-blocked."
        )
    host = (parsed.hostname or "").lower()
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise SystemExit(f"Refusing non-loopback host {host!r}: only loopback targets are permitted.")
    return base_url.rstrip("/")


def canonical_blueprint(
    org_id: str,
    prefix: str = "pharma_bp",
    pipeline_code: str = "BP-PHARMA-STD",
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for spec in STANDARD_5_SPACES:
        space_id = f"{prefix}_{spec.space_id_suffix}" if prefix else spec.space_id_suffix
        items.append(
            {
                "stage": spec.stage,
                "space_id": space_id,
                "org_id": org_id,
                "name": spec.display_name,
                "space_type": spec.space_type,
                "visibility": spec.visibility,
                "owner_department_id": spec.department_id,
                "pipeline_code": pipeline_code,
                "indication": spec.indication,
                "confidentiality_tier": spec.confidentiality_tier,
                "compliance_freeze": spec.compliance_freeze,
                "description": spec.description,
            }
        )
    return items


def sha256_json(data: Any) -> str:
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _http_json(
    method: str,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any] | None = None,
    timeout: float = 10.0,
) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8") or "{}"
            return resp.status, json.loads(text)
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", errors="replace") or "{}"
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = {"raw_error": text}
        return exc.code, parsed


def _extract_spaces_map(resp_body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw_list = resp_body.get("spaces") or resp_body.get("items") or resp_body.get("data") or []
    result: dict[str, dict[str, Any]] = {}
    if isinstance(raw_list, list):
        for item in raw_list:
            if isinstance(item, dict):
                sid = str(item.get("space_id") or item.get("id") or "").strip()
                if sid:
                    result[sid] = item
    return result


def reconcile_blueprint(
    *,
    mode: str,
    base_url: str,
    org_id: str,
    user_id: str,
    prefix: str = "pharma_bp",
    auth_token: str = "",
) -> dict[str, Any]:
    clean_url = validate_base_url(base_url)
    expected = canonical_blueprint(org_id=org_id, prefix=prefix)
    blueprint_sha = sha256_json(expected)

    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-Org-Id": org_id,
        "X-User-Id": user_id,
    }
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"

    existing_map: dict[str, dict[str, Any]] = {}
    list_status = None
    if mode in {"verify-only", "apply"}:
        list_status, list_body = _http_json("GET", f"{clean_url}/v2/spaces", headers)
        if list_status >= 400:
            raise RuntimeError(f"GET /v2/spaces failed with HTTP {list_status}: {list_body}")
        existing_map = _extract_spaces_map(list_body)

    results: list[dict[str, Any]] = []
    created_count = 0
    matched_count = 0
    missing_count = 0
    drifted_count = 0

    for item in expected:
        sid = item["space_id"]
        if mode == "dry-run":
            results.append({"stage": item["stage"], "space_id": sid, "action": "planned", "status": "DRY_RUN"})
            continue

        found = existing_map.get(sid)
        if found is None:
            if mode == "verify-only":
                missing_count += 1
                results.append({"stage": item["stage"], "space_id": sid, "action": "none", "status": "MISSING"})
                continue
            create_payload = {
                "space_id": sid,
                "name": item["name"],
                "space_type": item["space_type"],
                "visibility": item["visibility"],
                "owner_department_id": item["owner_department_id"],
                "description": item["description"],
                "metadata": {
                    "blueprint_version": BLUEPRINT_VERSION,
                    "industry_module": "pharma_rd",
                    "pharma": {
                        "pipeline_code": item["pipeline_code"],
                        "indication": item["indication"],
                        "rd_stage": item["stage"],
                        "confidentiality_tier": item["confidentiality_tier"],
                        "compliance_freeze": False,
                    },
                },
            }
            c_status, c_body = _http_json("POST", f"{clean_url}/v2/spaces", headers, create_payload)
            if c_status not in {200, 201}:
                raise RuntimeError(f"POST /v2/spaces for {sid} failed with HTTP {c_status}: {c_body}")
            created_count += 1
            results.append(
                {"stage": item["stage"], "space_id": sid, "action": "created", "http_status": c_status, "status": "ALIGNED"}
            )
            continue

        drifts: list[str] = []
        for field in ("space_type", "visibility", "owner_department_id"):
            actual_val = found.get(field)
            if actual_val is not None and actual_val != item[field]:
                drifts.append(f"{field}: expected={item[field]!r} actual={actual_val!r}")
        if drifts:
            drifted_count += 1
            results.append(
                {"stage": item["stage"], "space_id": sid, "action": "none", "status": "DRIFT", "drifts": drifts}
            )
        else:
            matched_count += 1
            results.append({"stage": item["stage"], "space_id": sid, "action": "none", "status": "ALIGNED"})

    report_core = {
        "blueprint_version": BLUEPRINT_VERSION,
        "mode": mode,
        "target_base_url": clean_url,
        "org_id": org_id,
        "prefix": prefix,
        "expected_count": len(expected),
        "list_http_status": list_status,
        "summary": {
            "matched": matched_count,
            "created": created_count,
            "missing": missing_count,
            "drifted": drifted_count,
        },
        "blueprint_sha256": blueprint_sha,
        "spaces": results,
    }
    report = {
        **report_core,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "report_sha256": sha256_json(report_core),
    }
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="API-first Pharma 5-Space Blueprint Provisioner")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="Print blueprint plan without HTTP calls")
    group.add_argument("--verify-only", action="store_true", help="Read-only GET /v2/spaces reconciliation")
    group.add_argument("--apply", action="store_true", help="Idempotently POST missing spaces via /v2/spaces")

    parser.add_argument("--base-url", default="http://127.0.0.1:18230", help="knowledge-sdk HTTP base URL")
    parser.add_argument("--org-id", default="pharma_demo_corp", help="Target synthetic org_id")
    parser.add_argument("--user-id", default="pharma_demo_user_researcher_lin", help="Acting principal user_id")
    parser.add_argument("--prefix", default="pharma_bp", help="Space ID prefix")
    parser.add_argument("--output", type=Path, help="Optional path to write JSON reconciliation report")
    args = parser.parse_args(argv)

    mode = "dry-run" if args.dry_run else ("verify-only" if args.verify_only else "apply")
    token = os.environ.get("KNOWLEDGE_SDK_TOKEN", "")
    report = reconcile_blueprint(
        mode=mode,
        base_url=args.base_url,
        org_id=args.org_id,
        user_id=args.user_id,
        prefix=args.prefix,
        auth_token=token,
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)

    if mode == "verify-only" and (report["summary"]["missing"] > 0 or report["summary"]["drifted"] > 0):
        return 2
    if mode == "apply" and report["summary"]["drifted"] > 0:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
