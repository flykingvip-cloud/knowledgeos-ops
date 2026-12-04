#!/usr/bin/env python3
"""CLI tool for QA / Regulatory (药监只读核查) GxP Audit Bundle Verification & Timeline Inspection.

Examples:
  # Fetch live from NexPharma and inspect as external regulatory auditor
  python3 scripts/nexpharma_gxp_inspect.py \
    --base-url http://127.0.0.1:3000 \
    --space-id SPC-KRAS-G12D \
    --role regulator_readonly

  # Verify a locally exported GxP bundle JSON file
  python3 scripts/nexpharma_gxp_inspect.py \
    --file /path/to/gxp-bundle.json \
    --role qa_compliance \
    --output inspection-report.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
OPS_CONSOLE_DIR = REPO_ROOT / "ops-console"
if str(OPS_CONSOLE_DIR) not in sys.path:
    sys.path.insert(0, str(OPS_CONSOLE_DIR))

import nexpharma_inspector as inspector  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="NexPharma GxP Audit Bundle Verifier & Cross-Repo Timeline Inspector (Read-Only SoD)"
    )
    src = parser.add_mutually_exclusive_group()
    src.add_argument(
        "--base-url",
        default="",
        help="NexPharma base URL (defaults to NEXPHARMA_BASE_URL env when neither --file nor --sample is set).",
    )
    src.add_argument(
        "--file",
        default="",
        help="Path to a locally exported NexPharma GxP audit bundle (.json).",
    )
    src.add_argument(
        "--sample",
        action="store_true",
        help="Inspect the built-in cryptographically signed SPC-KRAS-G12D demo bundle.",
    )
    parser.add_argument(
        "--space-id",
        default="SPC-KRAS-G12D",
        help="Space ID for live export (default: SPC-KRAS-G12D).",
    )
    parser.add_argument(
        "--role",
        default="regulator_readonly",
        choices=["regulator_readonly", "qa_compliance", "external_cro"],
        help="Inspector role controlling CONFIDENTIAL_IP redaction (default: regulator_readonly).",
    )
    parser.add_argument("--trace-id", default="", help="Optional trace_id filter.")
    parser.add_argument("--pipeline-code", default="", help="Optional pipeline_code filter.")
    parser.add_argument("--candidate-id", default="", help="Optional candidate_id filter (e.g. MF-108).")
    parser.add_argument(
        "--format",
        default="json",
        choices=["json", "csv"],
        help="Output format (default: json).",
    )
    parser.add_argument("--output", default="", help="Optional path to write the report.")
    args = parser.parse_args(argv)

    if args.sample:
        bundle = inspector.build_builtin_sample_bundle()
        source = "builtin_sample"
    elif args.file:
        path = Path(args.file).expanduser().resolve()
        bundle = inspector.load_gxp_bundle_file(path)
        source = f"local_file:{path.name}"
    else:
        base = (args.base_url or os.environ.get("NEXPHARMA_BASE_URL") or "").strip().rstrip("/")
        if not base:
            sys.stderr.write(
                "Error: specify --base-url (or NEXPHARMA_BASE_URL), --file, or --sample.\n"
            )
            return 2
        bundle = inspector.fetch_nexpharma_bundle(base, space_id=args.space_id)
        source = f"live:{base}"

    report = inspector.build_inspection_report(
        bundle,
        inspector_role=args.role,
        trace_id=args.trace_id,
        pipeline_code=args.pipeline_code,
        candidate_id=args.candidate_id,
        source=source,
    )

    if args.format == "csv":
        rendered = inspector.export_inspection_csv(report)
    else:
        rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"

    if args.output:
        out_path = Path(args.output).expanduser().resolve()
        out_path.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)

    return 0 if report["integrity"]["valid"] else 2


if __name__ == "__main__":
    sys.exit(main())
