"""100% synthetic, de-identified Pharma UAT fixture identifiers."""
from __future__ import annotations

# All names are obviously fictional. Do not replace with real company, patient, or employee data.
CORP_TENANT = "pharma_demo_corp"
TENANT_B = "pharma_demo_tenant_b_external"

USER_COMPLIANCE = "pharma_demo_user_compliance_officer"
USER_RESEARCHER = "pharma_demo_user_researcher_lin"
USER_CMC_LEAD = "pharma_demo_user_cmc_lead"
USER_TENANT_B_ADMIN = "pharma_demo_user_tenant_b_admin"

SPACE_PIPELINE_A = "pharma_demo_space_pipeline_a_ind"  # 管线 A · 临床前 / IND
SPACE_PIPELINE_B = "pharma_demo_space_pipeline_b_cmc"  # 管线 B · 机密 CMC
SPACE_PERSONAL_NOTES = "pharma_demo_space_researcher_notes"  # 研究员个人笔记
SPACE_TENANT_B = "pharma_demo_space_tenant_b_team"

KB_PIPELINE_A = "pharma_demo_kb_pipeline_a_ind"
KB_PIPELINE_B = "pharma_demo_kb_pipeline_b_cmc"
KB_PERSONAL = "pharma_demo_kb_researcher_notes"
KB_TENANT_B = "pharma_demo_kb_tenant_b"

AGENT_PIPELINE_A = "pharma_demo_agent_pipeline_a_restricted"  # 仅管线 A，deny personal

OFFICIAL_ACTIONS = (
    "read",
    "upload",
    "update",
    "delete",
    "manage_members",
    "manage_permissions",
    "archive",
    "transfer_ownership",
)
