"""Official Schema v7 policy titles and matrices (from pinned knowledge-sdk, not invented)."""
from __future__ import annotations

# Official SPACE-C05 eight independent actions (knowledge-sdk schema_v7.OFFICIAL_ACTIONS).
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

SPACE_TYPES = ("enterprise", "team", "personal")
TENANT_KINDS = ("enterprise", "independent_personal")

# Official five-layer Fail-Closed chain (SDK_SPACE_PERMISSION_MODEL.md / schema_v7.FIVE_LAYERS).
FIVE_LAYERS = (
    {
        "id": "layer_0",
        "name": "Layer 0：租户硬隔离（Tenant + PG FORCE RLS）",
        "english": "Identity-adjacent tenant hard isolation (Tenant + PG FORCE RLS)",
        "overridable": False,
    },
    {
        "id": "layer_1",
        "name": "Layer 1：身份与代次校验（Identity & Revocation）",
        "english": "Identity & Revocation",
        "overridable": False,
    },
    {
        "id": "layer_2",
        "name": "Layer 2：空间边界与生命周期（Space Gate）",
        "english": "Space Gate",
        "overridable": False,
    },
    {
        "id": "layer_3",
        "name": "Layer 3：知识库与文档细粒度 ACL（KB & Document Gate）",
        "english": "KB & Document Gate",
        "overridable": False,
    },
    {
        "id": "layer_4",
        "name": "Layer 4：Agent 权限交集与脱敏（User ∩ Agent & Redaction）",
        "english": "User ∩ Agent & Redaction",
        "overridable": False,
    },
)

# Official reserved titles from pinned schema_v7.RESERVED_TITLES.
RESERVED_TITLES = {
    "T-01": "Explicit enterprise tenant and tenant boundary",
    "T-02": "Flat Tenant-Space-KB, no parent",
    "T-03": "Same-org composite KB binding",
    "T-04": "Detach not archive and same-home reattach",
    "T-05": "Employee personal owner boundary",
    "T-06": "Enterprise admin no private-content shortcut",
    "T-07": "Two same-tenant collaboration groups isolation",
    "T-08": "Eight independent action grants",
    "T-09": "Explicit Deny precedence",
    "T-10": "Agent Space ceiling",
    "T-11": "KB fine-grained consumption scope",
    "T-12": "Knowledge-file scope",
    "T-13": "Deliverable scope",
    "T-14": "Folder scope",
    "T-15": "Current User intersection and current profile",
    "T-16": "Transactional revocation/outbox rollback",
    "T-17": "Current policy generation strictness/staleness",
    "T-18": "Future HTTP independent-version compatibility",
    "T-19": "Future Python candidate protocol compatibility",
    "T-20": "Future MCP candidate policy compatibility",
    "T-21": "External source missing assertion",
    "T-22": "External expired assertion",
    "T-23": "External provider outage",
    "T-24": "External revocation/tombstone/cursor",
    "T-25": "Polymorphic favorite current-ACL hydration",
    "T-26": "Future reviewed migration/rollback drill and security monotonicity",
    "T-27": "Personal-sharing/offboarding approval gating and full reviewed acceptance",
}

RESERVED_TITLES_ZH = {
    "T-01": "显式企业租户与租户边界",
    "T-02": "扁平 Tenant-Space-KB，无父子空间",
    "T-03": "同组织复合知识库绑定",
    "T-04": "解绑不是归档，且可回同一 home 再挂",
    "T-05": "员工个人空间所有者边界",
    "T-06": "企业管理员无私人内容快捷通道",
    "T-07": "同一租户内两个协作组相互隔离",
    "T-08": "八个相互独立的动作授权",
    "T-09": "显式 Deny 优先",
    "T-10": "Agent 空间天花板",
    "T-11": "知识库细粒度消费范围",
    "T-12": "知识文件范围",
    "T-13": "交付物范围",
    "T-14": "文件夹范围",
    "T-15": "当前用户交集与当前 Agent 档案",
    "T-16": "事务性吊销 / outbox 回滚",
    "T-17": "当前策略代次严格性 / 过期拒绝",
    "T-18": "未来 HTTP 独立版本兼容",
    "T-19": "未来 Python 候选协议兼容",
    "T-20": "未来 MCP 候选策略兼容",
    "T-21": "外部来源缺失断言",
    "T-22": "外部断言过期",
    "T-23": "外部提供方中断",
    "T-24": "外部吊销 / 墓碑 / 游标",
    "T-25": "多态收藏的当前 ACL 水合",
    "T-26": "经评审的迁移 / 回滚演练与安全单调性",
    "T-27": "个人分享 / 离岗审批门禁与完整评审验收",
}

# Seven official X-V21-* tracing keys (server.v2.V21_HEADER_TO_KEY).
V21_HEADER_TO_KEY = (
    ("x-v21-tenant-id", "tenant_id"),
    ("x-v21-user-id", "user_id"),
    ("x-v21-agent-id", "agent_id"),
    ("x-v21-trace-id", "trace_id"),
    ("x-v21-run-id", "run_id"),
    ("x-v21-plan-id", "plan_id"),
    ("x-v21-policy-generation", "policy_generation"),
)

# Governance order 总览-01T labelled view 2 as「T-08 个人空间隔离矩阵」.
# The pinned official catalog (knowledge-sdk@28cd6473, schema_v7.RESERVED_TITLES)
# assigns personal-owner isolation to T-05 / T-06, and T-08 to the eight
# independent action grants. The console presents both, and does not invent a
# new T-08 meaning.
TITLE_MAPPING_NOTE = (
    "总览-01T 视图 2 所称「T-08 个人空间隔离矩阵」在冻结钉 knowledge-sdk 官方目录中"
    "对应 T-05（员工个人空间所有者边界）与 T-06（企业管理员无私人内容快捷通道），"
    "并由 Layer 2 `PERSONAL_OWNER_BOUNDARY` 与 Layer 4 `AGENT_PERSONAL_DENIED` / T-10 共同执行。"
    "官方 T-08 标题为「八个相互独立的动作授权」（read / upload / update / delete / "
    "manage_members / manage_permissions / archive / transfer_ownership）。"
    "本控制台按冻结钉官方编号展示，不另行发明政策。"
)

PERSONAL_SPACE_MATRIX = [
    {
        "actor": "个人空间所有者（员工）",
        "target": "本人的 personal space",
        "expected": "允许（在 Layer 1–3 其他条件满足时）",
        "layer": "layer_2",
        "code": "allow",
        "official_case": "T-05",
    },
    {
        "actor": "同租户其他员工",
        "target": "他人 personal space",
        "expected": "拒绝",
        "layer": "layer_2",
        "code": "PERSONAL_OWNER_BOUNDARY",
        "official_case": "T-05",
    },
    {
        "actor": "企业管理员 / 合规官",
        "target": "员工 personal space 的私人内容",
        "expected": "拒绝（无私人内容快捷通道）",
        "layer": "layer_2",
        "code": "PERSONAL_OWNER_BOUNDARY",
        "official_case": "T-06",
    },
    {
        "actor": "同租户另一协作组（team space）成员",
        "target": "非本组成员的 team space / KB",
        "expected": "拒绝",
        "layer": "layer_2 / layer_3",
        "code": "SPACE_NOT_MEMBER / grant miss",
        "official_case": "T-07",
    },
    {
        "actor": "外部隔离租户 B 的任何主体",
        "target": "本企业租户的任何空间",
        "expected": "拒绝（租户硬隔离 + FORCE RLS）",
        "layer": "layer_0",
        "code": "TENANT_MISMATCH / RLS",
        "official_case": "T-01",
    },
    {
        "actor": "受限 Agent（deny_personal_spaces=true 或空间不在天花板内）",
        "target": "personal space 或未授权空间",
        "expected": "拒绝",
        "layer": "layer_4",
        "code": "AGENT_PERSONAL_DENIED / AGENT_SPACE_CEILING",
        "official_case": "T-10",
    },
]

AGENT_CEILING_RULES = [
    "Agent 必须存在当前代次的 ks_v7_agent_profile，且 active。",
    "目标 space_id 必须落在 allowed_space_ids 内，否则 AGENT_SPACE_CEILING。",
    "若配置了 allowed_space_types，space_type 必须命中，否则 AGENT_SPACE_TYPE_DENIED。",
    "deny_personal_spaces=true 时，对 personal 空间返回 AGENT_PERSONAL_DENIED。",
    "最终授权是 User ∩ Agent：用户侧 Layer 2/3 通过不能抬高 Agent 天花板。",
    "任务范围 task_scope 只能再收窄，不能扩张。",
]

CIRCUIT_BREAKER_STATES = [
    {
        "id": "both_off_fail_closed",
        "label": "双开关关闭 + fail-closed（0 字节熔断回退）",
        "OPENBOT_KNOWLEDGE_SDK_V2_ENABLED": False,
        "SPACE_FAVORITES_V7_ADAPTER_ENABLED": False,
        "fail_closed": True,
        "production_authorized": True,
        "note": "生产要求的默认回退态。关闭开关时不输出密钥或业务载荷（0 字节回退）。",
    },
    {
        "id": "v2_only",
        "label": "仅 OPENBOT_KNOWLEDGE_SDK_V2_ENABLED=true",
        "OPENBOT_KNOWLEDGE_SDK_V2_ENABLED": True,
        "SPACE_FAVORITES_V7_ADAPTER_ENABLED": False,
        "fail_closed": True,
        "production_authorized": False,
        "note": "非生产授权态。本包不得在生产打开此开关。",
    },
    {
        "id": "favorites_adapter_only",
        "label": "仅 SPACE_FAVORITES_V7_ADAPTER_ENABLED=true",
        "OPENBOT_KNOWLEDGE_SDK_V2_ENABLED": False,
        "SPACE_FAVORITES_V7_ADAPTER_ENABLED": True,
        "fail_closed": True,
        "production_authorized": False,
        "note": "非生产授权态。本包不得在生产打开此开关。",
    },
    {
        "id": "both_on",
        "label": "双开关打开",
        "OPENBOT_KNOWLEDGE_SDK_V2_ENABLED": True,
        "SPACE_FAVORITES_V7_ADAPTER_ENABLED": True,
        "fail_closed": True,
        "production_authorized": False,
        "note": "非生产授权态。即使未来获令打开，仍须 fail-closed，不得 fail-open。",
    },
]
