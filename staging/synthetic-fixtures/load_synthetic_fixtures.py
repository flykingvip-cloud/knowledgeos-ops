#!/usr/bin/env python3
"""Load obviously fictional multi-tenant fixtures into the isolated Staging DB.

Never print a DSN or password. Requires FORCE RLS session GUC per tenant.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

TENANTS = (
    {
        "org_id": "tenant_alpha",
        "admin_id": "user_alpha_admin",
        "employee_id": "user_alpha_employee",
        "kb_id": "kb_alpha_main",
        "doc_id": "doc_alpha_handbook",
        "title": "Alpha Synthetic Handbook",
    },
    {
        "org_id": "tenant_beta",
        "admin_id": "user_beta_admin",
        "employee_id": "user_beta_employee",
        "kb_id": "kb_beta_main",
        "doc_id": "doc_beta_handbook",
        "title": "Beta Synthetic Handbook",
    },
)


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load_fixtures(conn):
    """Insert v5-compatible synthetic rows. conn must be the staging app role."""
    now = _now()
    with conn.cursor() as cur:
        for tenant in TENANTS:
            org = tenant["org_id"]
            cur.execute("SELECT set_config('app.current_org_id', %s, false)", (org,))
            cur.execute(
                "INSERT INTO knowledge_bases(kb_id, org_id, data) VALUES (%s, %s, %s) "
                "ON CONFLICT (kb_id) DO NOTHING",
                (tenant["kb_id"], org, json.dumps({"title": tenant["title"], "synthetic": True})),
            )
            cur.execute(
                "INSERT INTO resource_directory(kind, id, tenant) VALUES (%s, %s, %s) "
                "ON CONFLICT (kind, id) DO NOTHING",
                ("kb", tenant["kb_id"], org),
            )
            for user_id, role in (
                (tenant["admin_id"], "admin"),
                (tenant["employee_id"], "employee"),
            ):
                cur.execute(
                    "INSERT INTO kb_members(org_id, kb_id, user_id, role) "
                    "VALUES (%s, %s, %s, %s) ON CONFLICT (kb_id, user_id) DO NOTHING",
                    (org, tenant["kb_id"], user_id, role),
                )
                cur.execute(
                    "INSERT INTO identity_principals("
                    "org_id, user_id, external_id, username, active, policy_generation, "
                    "roles_json, department_ids_json, org_roles_json, clearance_level, "
                    "clearance_tags_json, updated_at, data) "
                    "VALUES (%s, %s, %s, %s, 1, 1, %s, '[]', '[]', 'internal', '[]', %s, %s) "
                    "ON CONFLICT (org_id, user_id) DO NOTHING",
                    (
                        org,
                        user_id,
                        "synthetic:" + user_id,
                        user_id,
                        json.dumps([role]),
                        now,
                        json.dumps({"synthetic": True, "role": role}),
                    ),
                )
                cur.execute(
                    "INSERT INTO resource_directory(kind, id, tenant) VALUES (%s, %s, %s) "
                    "ON CONFLICT (kind, id) DO NOTHING",
                    ("user", user_id, org),
                )
            cur.execute(
                "INSERT INTO documents(doc_id, org_id, kb_id, data, space_type, "
                "governance_tier, access_level, lifecycle_state, archived, revoked) "
                "VALUES (%s, %s, %s, %s, 'enterprise', 'l1_agile', 'internal', 'published', 0, 0) "
                "ON CONFLICT (doc_id) DO NOTHING",
                (tenant["doc_id"], org, tenant["kb_id"], json.dumps({"title": tenant["title"]})),
            )
            cur.execute(
                "INSERT INTO document_versions(org_id, doc_id, version, data) "
                "VALUES (%s, %s, 1, %s) ON CONFLICT (doc_id, version) DO NOTHING",
                (org, tenant["doc_id"], json.dumps({"body": "synthetic fixture text", "version": 1})),
            )
            cur.execute(
                "INSERT INTO resource_directory(kind, id, tenant) VALUES (%s, %s, %s) "
                "ON CONFLICT (kind, id) DO NOTHING",
                ("doc", tenant["doc_id"], org),
            )
        cur.execute("SELECT set_config('app.current_org_id', '', false)")
    if hasattr(conn, "commit") and not conn.autocommit:
        conn.commit()
    return {
        "tenants": [t["org_id"] for t in TENANTS],
        "principals_per_tenant": ["admin", "employee"],
        "source": "staging/synthetic-fixtures/load_synthetic_fixtures.py",
    }
