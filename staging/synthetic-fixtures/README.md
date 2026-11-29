# Synthetic fixtures (non-production)

All names and identifiers below are obviously fictional. They must never be
replaced with real tenant, user, or production data.

Tenants:

- `tenant_alpha` — synthetic enterprise tenant
  - admin principal: `user_alpha_admin`
  - employee principal: `user_alpha_employee`
  - knowledge base: `kb_alpha_main`
  - document: `doc_alpha_handbook` (version 1)
- `tenant_beta` — synthetic enterprise tenant
  - admin principal: `user_beta_admin`
  - employee principal: `user_beta_employee`
  - knowledge base: `kb_beta_main`
  - document: `doc_beta_handbook` (version 1)

Loader: `load_synthetic_fixtures.py`. The script sets `app.current_org_id`
per tenant because FORCE ROW LEVEL SECURITY applies to the table-owner
staging role. Fixtures are applied on the Schema v5 catalog (after
`migrations.apply`) so the official `upgrade_v6` backfill of
`document_versions.version_id` is exercised.
