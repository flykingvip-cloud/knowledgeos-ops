# NexPharma + KnowledgeOS + OpenBot 联调 5 步硬验收与 QA / 药监只读核查 Runbook

> **职责边界**：本 Runbook 与配套工具归属 `knowledgeos-ops`（QA / 药监只读核查端 & SRE 验收），严禁修改产品仓（`knowledge-sdk`、`openbot-vp`、`NexPharma`）。`ops-console` 保持严格只读（`READ_ONLY_SOD`，仅开放 `GET` 路由）。

---

## 1. 环境准备

```bash
export NEXPHARMA_BASE_URL="http://127.0.0.1:3000"   # 灵犀药枢-NexPharma 服务地址
export OPS_CONSOLE_PORT="18721"                      # knowledgeos-ops 控制台端口（仅绑定 127.0.0.1）
```

启动 `ops-console`（查看「视图 5 · 灵犀 GxP 核查与跨仓时间线」）：

```bash
cd ops-console
python3 app.py --bind 127.0.0.1 --port "${OPS_CONSOLE_PORT:-18721}"
# 浏览器打开 http://127.0.0.1:18721/ 并切换至「视图 5」
```

---

## 2. 一键执行 5 步联调硬验收（SRE / QA）

```bash
python3 scripts/nexpharma_5step_acceptance.py \
  --base-url "${NEXPHARMA_BASE_URL}" \
  --space-id SPC-KRAS-G12D \
  --project-id PRJ-KRAS-G12D \
  --other-space-id SPC-TYK2-JH2 \
  --output /tmp/nexpharma-5step-report.json
```

退出码：`0` 表示 5 步硬验收全部通过；`1` 表示存在未通过门控。报告内含不可篡改 `report_sha256` 与每步 `checks` 明细。

### 5 步硬验收门控明细

| 步骤 | 门控目标 | 核验接口与断言 |
| :--- | :--- | :--- |
| **Step 1** | 探针自检 | `GET /api/health` 返回 `ok: true`；`POST /api/integration/probe` 返回 `mode`、`hmacConfigured`、`mcpAuthConfigured`、`outboxPendingCount` |
| **Step 2** | 双端 409 冻结与 SoD 解冻 | 1) `POST /api/knowledge/v2/spaces/SPC-KRAS-G12D/freeze` 成功；<br>2) `POST /api/knowledge/v2/assets` 返回 **HTTP 409** `SPACE_COMPLIANCE_FROZEN`；<br>3) `PUT /api/nexpharma/state`（带 `X-Pipeline-Id: PRJ-KRAS-G12D`）返回 **HTTP 409** `SPACE_COMPLIANCE_FROZEN`；<br>4) 非 QA 角色调用 `/unfreeze` 返回 **HTTP 403**；<br>5) `X-OpenBot-Role: QA 合规官` 调用 `/unfreeze` 返回 **HTTP 200** |
| **Step 3** | Outbox 断网重放 | `GET /api/integration/outbox` 读取队列状态；`POST /api/integration/outbox/replay` 执行幂等重放并返回最新 `outbox.pendingCount` / `deliveredCount`（断网堆积场景下断言 `pendingCount == 0`） |
| **Step 4** | 跨管线 & CRO & QA SoD 403 硬隔离与 `ks_v7_security_event` 落盘 | 1) `X-OpenBot-Allowed-Pipelines: PRJ-KRAS-G12D` 越权访问 `SPC-TYK2-JH2` 返回 **403**；<br>2) `X-OpenBot-Role: 外部 CRO` 请求 `/api/knowledge/v2/assets` 返回 **403**；<br>3) `X-OpenBot-Role: QA 合规官` 写入资产返回 **403**；<br>4) 拉取 `GET /api/knowledge/v2/audit/export?spaceId=SPC-KRAS-G12D`，严格通过 `bundleSha256` + 事件哈希链校验，且确认 `ks_v7_security_event`（409/403）完整落盘 |
| **Step 5** | 数字人全自动闭环与 CRO 外发回执 | 1) `POST /api/integration/openbot/autonomous-cycle` 触发 AI4S → 事件总线 → 数字人提案；<br>2) `GET /api/integration/openbot/proposals` 检索待审提案并由科学家调用 `POST /proposals/{id}/review` 批准；<br>3) `GET /api/integration/openbot/cro-handoffs` 验证 `emailDraft.smilesRedacted === true`；<br>4) `POST /cro-handoffs/{id}/followup`（`action: "cro_ack"`）回写接单回执并验证 `status === "cro_acked"`；<br>5) 终态拉取 GxP 核查包复验 `bundleSha256` |

---

## 3. QA / 药监只读核查导证与完整性校验

### 3.1 CLI 离线/在线核查

```bash
# 直连灵犀导出 GxP 核查包并以外部药监核查员视角脱敏检视
python3 scripts/nexpharma_gxp_inspect.py \
  --base-url "${NEXPHARMA_BASE_URL}" \
  --space-id SPC-KRAS-G12D \
  --role regulator_readonly \
  --output /tmp/gxp-inspection.json

# 校验本地导出的 GxP 核查包 JSON（篡改将返回退出码 2）
python3 scripts/nexpharma_gxp_inspect.py \
  --file /path/to/KnowledgeOS-GxP-SPC-KRAS-G12D.json \
  --role qa_compliance

# 导出跨仓 trace_id 时间线 CSV
python3 scripts/nexpharma_gxp_inspect.py \
  --file /path/to/KnowledgeOS-GxP-SPC-KRAS-G12D.json \
  --role regulator_readonly \
  --format csv \
  --output /tmp/gxp-timeline.csv
```

### 3.2 `bundleSha256` 与事件哈希链校验规则

与 `NexPharma/src/server/knowledgeGateway.ts` 保持字节级一致：

1. **先校验后脱敏**：严格在原始未脱敏 JSON 上计算 `bundleSha256` 与每条事件的 `entryHash`，防止脱敏视图破坏密码学校验。
2. **`bundleSha256`**：剔除 `bundleSha256` 键后保留原键顺序，使用 `ensure_ascii=False, separators=(",", ":")` 序列化并计算 SHA-256（与 JS `sha256Hex(JSON.stringify(bundleCore))` 等价）。
3. **事件哈希链**：按时间正序（`reversed(auditEvents)`）逐条校验：
   `SHA-256(prevHash|eventId|spaceId|eventType|httpStatus|targetId|summary|timestamp) == entryHash`。
   > **契约说明**：当按 `spaceId` 过滤导出且全局 `auditChain` 中夹杂其他管线事件时，`prevHash` 可能出现跨空间跳链（`warnings` 明确标注），此时仍强制要求所有事件的 `entryHash` 与整包 `bundleSha256` 100% 匹配。

### 3.3 跨仓全局主键时间线串联

核查端以 `trace_id` 为主线，联合以下 7 个全局主键串联「OpenBot 数字人提案 → 灵犀科学家复核执行 / PCC 锁定 → KnowledgeOS 资产入库与 `:freeze` 冻结」：

- `trace_id`
- `tenant_id`
- `pipeline_code`
- `candidate_id`
- `snap_id`
- `kb_snapshot_version`
- `model_version`

同时在审计视图与报告中区分展示：
- **人机双轨**：`actor_type`（`HUMAN` / `HUMAN_CONFIRMED_AGENT` / `SYSTEM`）、`agent_id`、`signature_meaning`
- **`ks_v7_security_event` 四类高亮统计**：`PIPELINE_ACL_DENIED_403`、`SOD_WRITE_BLOCKED_403`、`CRO_ACCESS_DENIED_403`、`COMPLIANCE_WRITE_BLOCKED_409`

### 3.4 角色分级 `CONFIDENTIAL_IP` 脱敏矩阵

| 核查角色 (`role`) | `CONFIDENTIAL_IP` 标题 | `CONFIDENTIAL_IP` 分子结构 / SMILES 字段 | 审计哈希链与 7 键元数据 |
| :--- | :--- | :--- | :--- |
| `qa_compliance`（内部 QA 合规官） | 原样保留 | 保留受控引用，清除凭证与 PII | 全量可见 |
| `regulator_readonly`（外部药监核查员） | 原样保留 | `smilesOrSeq`/`scaffoldSummary` 等结构字段脱敏为 `[CONFIDENTIAL_IP_STRUCTURE_REDACTED]`，正文 SMILES 替换为 `CONFIDENTIAL_SMILES_REF::<mol>:<sha10>` | 全量可见 |
| `external_cro`（外部 CRO） | 屏蔽为 `[CONFIDENTIAL_IP REDACTED]` | 标题、摘要、全文及全部结构字段强制脱敏 | 仅受控非 IP 摘要 |
