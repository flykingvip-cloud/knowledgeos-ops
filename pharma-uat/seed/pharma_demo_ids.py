"""100% synthetic, de-identified Pharma UAT fixture identifiers and sample documents."""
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

DEPT_PIPELINE_A = "dept_oncology_pipeline_a"
DEPT_PIPELINE_B = "dept_cmc_pipeline_b"

KB_PIPELINE_A = "pharma_demo_kb_pipeline_a_ind"
KB_PIPELINE_B = "pharma_demo_kb_pipeline_b_cmc"
KB_PERSONAL = "pharma_demo_kb_researcher_notes"
KB_TENANT_B = "pharma_demo_kb_tenant_b"

# Pre-registered slot: reserved space/KB id on the restricted agent profile
# before the space or KB is materialized (official v2/v7 space-bridge model).
SLOT_PREREGISTERED = "pharma_demo_slot_preregistered_c"

# Detached KB (T-04): home remains a team space; space_id is NULL; not archived.
KB_DETACHED = "pharma_demo_kb_detached"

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

SYNTHETIC_MARKER = "【100% 合成样板 / SYNTHETIC DEMO ONLY — NOT A REAL TRIAL, FILING, OR CMC RECORD】"

# Two pre-placed sample documents per pipeline (Wave-V22-C2 / Pharma UAT Kit V2).
PIPELINE_A_DOCUMENTS = [
    {
        "file_id": "pharma_demo_doc_a_ind_brief_001",
        "kb_id": KB_PIPELINE_A,
        "space_id": SPACE_PIPELINE_A,
        "title": "SYN-IND-BRIEF-001：虚构分子 SYN-MOL-A001 临床前综述（合成样板）",
        "synthetic_marker": SYNTHETIC_MARKER,
        "body": (
            SYNTHETIC_MARKER + "\n"
            "文档编号：SYN-IND-BRIEF-001\n"
            "适用空间：管线 A-临床前/IND（pharma_demo_space_pipeline_a_ind）\n"
            "虚构分子：SYN-MOL-A001（非真实化学实体，无 CAS，无真实适应症）\n"
            "摘要：本页只用于现场验收演示「建空间 / 绑 KB / 文档入库」与 RAG 溯源。"
            "文中所有剂量、种属、NOAEL、试验编号均为占位符，例如 DEMO-GLP-0000、"
            "FAKE-SPECIES-RAT-X、SYN-DOSE-0MG。不得把本页当作申报资料、伦理批件或真实试验结果。\n"
            "溯源提示：检索词建议使用「SYN-MOL-A001」或「SYN-IND-BRIEF-001」。\n"
        ),
    },
    {
        "file_id": "pharma_demo_doc_a_ind_gap_002",
        "kb_id": KB_PIPELINE_A,
        "space_id": SPACE_PIPELINE_A,
        "title": "SYN-IND-GAP-002：虚构 IND 模块缺口清单（合成样板）",
        "synthetic_marker": SYNTHETIC_MARKER,
        "body": (
            SYNTHETIC_MARKER + "\n"
            "文档编号：SYN-IND-GAP-002\n"
            "适用空间：管线 A-临床前/IND（pharma_demo_space_pipeline_a_ind）\n"
            "清单仅演示文档入库幂等性：模块 M2/M3 的占位缺口（例如「SYN-MODULE-M2-MISSING-TOC」）。"
            "不含真实药学、毒理或临床数据，亦无真实监管往来编号。\n"
            "若在其他空间检索到本文件，应视为验收失败。\n"
        ),
    },
]

PIPELINE_B_DOCUMENTS = [
    {
        "file_id": "pharma_demo_doc_b_cmc_process_001",
        "kb_id": KB_PIPELINE_B,
        "space_id": SPACE_PIPELINE_B,
        "title": "SYN-CMC-PROCESS-001：虚构制剂工艺路线卡片（机密 CMC 合成样板）",
        "synthetic_marker": SYNTHETIC_MARKER,
        "body": (
            SYNTHETIC_MARKER + "\n"
            "文档编号：SYN-CMC-PROCESS-001\n"
            "适用空间：管线 B-机密 CMC（pharma_demo_space_pipeline_b_cmc）\n"
            "本卡片描述一条完全虚构的「SYN-ROUTE-B-RED」工艺：步骤 STEP-DEMO-1 / STEP-DEMO-2，"
            "物料代号 SYN-EXC-000，参数均为 0 的占位值。这不是真实工艺规程、批记录或供应商信息。\n"
            "验收用途：受限管线 A Agent 跨管线检索 CMC 必须 0 泄露；本页只应出现在管线 B 空间。\n"
        ),
    },
    {
        "file_id": "pharma_demo_doc_b_cmc_spec_002",
        "kb_id": KB_PIPELINE_B,
        "space_id": SPACE_PIPELINE_B,
        "title": "SYN-CMC-SPEC-002：虚构质量标准与杂质谱说明（机密 CMC 合成样板）",
        "synthetic_marker": SYNTHETIC_MARKER,
        "body": (
            SYNTHETIC_MARKER + "\n"
            "文档编号：SYN-CMC-SPEC-002\n"
            "适用空间：管线 B-机密 CMC（pharma_demo_space_pipeline_b_cmc）\n"
            "杂质编号使用明显虚构前缀 SYN-IMP-ZX-00，限度写成「DEMO-LIMIT-NOT-A-SPEC」。"
            "禁止把本页解读为真实质量标准、稳定性数据或放行标准。\n"
            "检索词「SYN-CMC-SPEC-002」仅应在管线 B 授权主体下命中。\n"
        ),
    },
]

ALL_DOCUMENTS = PIPELINE_A_DOCUMENTS + PIPELINE_B_DOCUMENTS
