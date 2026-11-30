# V22_C2_TEAM_C_PHARMA_UAT_STAGE2_DELIVERY_REPORT

- 授权令：`AUTH-V22-PHARMA-UAT-STAGE2-E2E-CLOSURE`
- 任务包：Wave-V22-C2
- 归档编号：总览-01U
- 执行方：Team C（Ops 运维与安全托管）
- 时区：Asia/Shanghai
- 执行主机：UPBEYONDdeMacBook-Pro.local（Owner Mac 既有 checkout）
- 仓库：Private `flykingvip-cloud/knowledgeos-ops`
- 基线提交（本包开始前，已接受 TEAM_C_WAVE_V22_C1_CLEAN_ACCEPT）：`6ff66812f5d2fa1f6a1447b889cab7d3331a1717`

## 1. 任务完成情况

本包在红线内将 Ops 控制台升级为 V1.1、将医药验收包升级为 V2，并落盘常驻试点隔离编排脚本的离线干跑；**未**改写已接受的 `pinned-releases/v2.1-freeze.json`，**未**实际拉起 Demo-Prod，**未**重挂官方 18210，**未**向官方 Staging 灌入医药样板。

| 任务 | 路径 | 状态 |
| --- | --- | --- |
| Ops 控制台 V1.1 | `ops-console/` | 完成，自检已实跑，failures=0 |
| 医药验收包 V2 | `pharma-uat/` | 完成，官方 Staging 防误写护栏仍在，SQLite 预演已实跑 |
| 常驻试点隔离编排（仅脚本 + 干跑） | `runbooks/p2-precheck/demo-prod-pilot/` | 完成，离线干跑 PASS；未拉起 |
| 交卷报告 / 哈希 / 零密钥扫描 / 日志 | 本文件、`SHA256SUMS.txt`、evidence 日志 | 见第 6–8 节 |

## 2. 冻结钉（只读核验，未修改）

`pinned-releases/v2.1-freeze.json` SHA-256 仍为  
`f168c0d2c95f2655912b75833076954a94ccc5890f969a1254cb4a7fb225f404`。

| 项 | 值 |
| --- | --- |
| knowledge-sdk 当前活跃锚点 | `28cd6473ec241c14a4d0993116164555b60b4ced` |
| openbot-vp 当前活跃锚点 | `dace9fd9e45dd74360ec2fe5889bcc13e2b2fc0b` |
| `postgres_schema.sql` 字节锁 | `30a218734fe49bc4b7625b215603f8d85a63da4742bdddfecfe0fa869d338a6e` |
| 历史追溯 | `2028de56` / `e84809a` / `3c72ce0` / `c3ad32fb` |
| `schema_v7_prod_migration_authorized` | `false` |
| `product_repos_write_authorized` | `false` |
| `prod_data_export_by_agents` | `FORBIDDEN` |

## 3. Ops 控制台 V1.1

路径：`ops-console/`。启动：`ops-console/start.sh`（默认 `http://127.0.0.1:18721/`，拒绝非 loopback）。凭证仅运行时读取 gitignored `staging/.env.staging` 的键存在性；探活优先 `docker exec`，页面与 API 不输出口令。治理接口基址由 `KNOWLEDGEOS_SDK_BASE_URL` 指定，默认仍为官方 `http://127.0.0.1:18210`，本包不重挂该端口。

升级要点：

- 视图 2 增加 `GET /v2/spaces/{space_id}/kbs` 回显空间已绑定 KB；SDK 离线时优雅降级，五层 Fail-Closed、官方 T-08 八动作、T-05 / T-06 个人空间隔离矩阵与（若可达）只读活体盘点仍可展示。官方编号沿用 C1 已接受的纠偏，不把个人空间隔离改标为 T-08。
- 视图 3 对接 `GET /v2/audit/events` 的 `path_prefix`、`method`、`http_status` 筛选，按「空间治理 / 文档入库 / RAG 检索 / 收藏夹」分类，红色高亮 403 / `PERMISSION_DENIED`，CSV / JSON 导出保留当前筛选条件。接口不可用时回退到 `ks_v7_security_event` / `audit_events` 并套用同一组筛选。
- `ops-console/selftest.py` 同时覆盖离线降级与在线 Mock SDK 双向联调。Mock 由自检在 `127.0.0.1:18741` 拉起并拆除，不占用官方 18210。自检临时控制台端口为 `18731` / `18732`。

自检于 2026-11-30 11:39:07–11:39:10（Asia/Shanghai）实跑，**failures=0**。日志：`runbooks/p2-precheck/evidence/WAVE_V22_C2_OPS_CONSOLE_SELFTEST.log`。当时官方 18210 仍未监听，视图 1 如实降级 `knowledge-sdk-18210`，核心数据面（55432 / 16333）健康；在线阶段由自检在 `127.0.0.1:18741` 拉起 Mock SDK 并在结束后拆除。

## 4. 医药验收包 V2

路径：`pharma-uat/`。幂等合成灌数脚本为管线 A（临床前/IND）与管线 B（机密 CMC）各预置 2 份 100% 合成文档，正文带有 `SYNTHETIC DEMO ONLY` 水印，非真实试验或 CMC 数据。脚本继续拒绝官方库名 `knowledgeos_v21_staging` 以及本机官方端口 `127.0.0.1:55432`（含 localhost / `::1`）。本包未向官方 Staging 灌入样板。

《15 分钟医药研发客户现场验收剧本》已升级为完整 5 幕实操版：建空间/绑 KB/文档入库 → RAG 检索溯源与一键收藏 → 4 组越权红蓝实弹对抗（含跨管线搜 CMC 且 0 泄露）→ Ops 台按 403 与 trace_id 查出七键审计并导出 CSV → 不可变三元组 / 冷备 0.29119 秒 RTO / 0 字节熔断证明。第五幕引用 Wave-V22-C1 既有冷备证据（备份 SHA-256 `b7f3aed4dd0453ca4009e7a810b85afe1bdba152401fac60004b943051c6dccb`），不在官方库上重跑恢复。

SQLite 预演于 2026-11-30 11:39:07（Asia/Shanghai）实跑，管线 A/B 文档各 2 份，合成水印 4/4，**PASS**。日志：`runbooks/p2-precheck/evidence/WAVE_V22_C2_SQLITE_REHEARSAL.log`。预演库写入 gitignored 路径 `staging/.local/pharma-uat/`，未入库。

## 5. 常驻试点隔离编排（未拉起）

路径：`runbooks/p2-precheck/demo-prod-pilot/`。规划端口全部为 loopback，且独立于官方 Staging 与主控制台：

- Postgres `127.0.0.1:25432` / 库名 `knowledgeos_v22_demo_prod_pilot`
- Qdrant `127.0.0.1:26333`
- 预留 SDK `127.0.0.1:28210`、试点控制台 `127.0.0.1:28721`
- Compose 项目名 `knowledgeos-v22-demo-prod-pilot`

`start.sh` / `stop.sh` 在本波一律拒绝改变运行时状态（包括误把本波令牌当作启动授权）。`patrol.sh` 只读。离线干跑于 2026-11-30 11:39:11–11:39:14（Asia/Shanghai）实跑，**failures=0**。入口：`runbooks/p2-precheck/demo-prod-pilot/dryrun.sh`，日志 `runbooks/p2-precheck/evidence/WAVE_V22_C2_DEMO_PROD_PILOT_DRYRUN.log`。干跑只做 `bash -n`、`docker compose config` 与端口/名称隔离核验，不 `up`；`start.sh` / `stop.sh` 均拒绝改变运行时。

## 6. 红线声明（本包实际未做的动作）

- 未写入 `flykingvip-cloud/knowledge-sdk` 或 `flykingvip-cloud/openbot-vp`（`product_repos_write_authorized=false`）。
- 未触碰任何外部 / 生产数据库，未在官方 Staging 上执行新的 schema 迁移或 DDL（`schema_v7_prod_migration_authorized=false`）。
- 未导出或复制生产数据（`prod_data_export_by_agents=FORBIDDEN`）。
- 未停止、重启或拆除官方容器 `knowledgeos-v21-staging-postgres` / `knowledgeos-v21-staging-qdrant`。
- 未把 dump 恢复到 `knowledgeos_v21_staging`，也未为引用 RTO 而重跑覆盖恢复。
- 未重挂、启动或停止官方 18210，未触碰 18220 / 18799 / 6333。
- 未向官方 Staging 灌入 Pharma UAT 样板。
- 未实际拉起 Dedicated Demo-Prod / 常驻试点环境。
- 未打印或提交 `staging/.env.staging` 内容，未把 dump / 密钥 / SQLite 预演库入库，无 force-push，未改变仓库可见性，未修改冻结钉。

## 7. 交卷哈希与零密钥扫描

`SHA256SUMS.txt` 按既有模式列出已跟踪文件的 SHA-256（不含 `SHA256SUMS.txt` 自身）。冻结行必须仍为 `f168c0d2c95f2655912b75833076954a94ccc5890f969a1254cb4a7fb225f404  pinned-releases/v2.1-freeze.json`。`git ls-files` 零密钥扫描证明见提交说明：跟踪文件中无 `.env`、dump、pem、key 或 `staging/.env.staging`；该环境文件仅存在于本机且已被 gitignore。

## 8. 如何复验

```bash
# 只读复验官方 Staging 仍健康（不要拆除）
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:16333/readyz
docker inspect knowledgeos-v21-staging-postgres --format '{{.State.Health.Status}}'

# 启动控制台 V1.1（主入口仍为 18721）
ops-console/start.sh

# 再跑控制台自检（含离线降级 + Mock SDK 在线联调 + SQLite 预演）
python3 ops-console/selftest.py

# 仅预演医药样板（写入 gitignored 路径，不碰官方库）
python3 pharma-uat/seed/load_pharma_demo_fixtures.py \
  --sqlite staging/.local/pharma-uat/pharma_uat_v2_rehearsal.sqlite \
  --rehearsal-log runbooks/p2-precheck/evidence/WAVE_V22_C2_SQLITE_REHEARSAL.log

# 试点编排离线干跑（不拉起）
runbooks/p2-precheck/demo-prod-pilot/dryrun.sh

# 核验哈希
shasum -a 256 -c SHA256SUMS.txt
```

未经新的书面令，不得把本包理解为 P2 生产迁移授权，也不得建设、切换或实际拉起独立 Demo-Prod 主机。
