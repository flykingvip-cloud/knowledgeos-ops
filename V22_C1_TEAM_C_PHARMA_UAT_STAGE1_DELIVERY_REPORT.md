# V22_C1_TEAM_C_PHARMA_UAT_STAGE1_DELIVERY_REPORT

- 授权令：`AUTH-V22-PHARMA-UAT-STAGE1-LAUNCH`
- 任务包：Wave-V22-C1
- 归档编号：总览-01T
- 执行方：Team C（Ops 运维与安全托管）
- 时区：Asia/Shanghai
- 执行主机：UPBEYONDdeMacBook-Pro.local（Owner Mac 既有 checkout）
- 仓库：Private `flykingvip-cloud/knowledgeos-ops`
- 基线提交（本包开始前）：`b49d0b2394e08d830f08d78d617fc91ac36222cd`

## 1. 任务完成情况

本包在红线内完成三棵交付树与交卷材料，**未**改写已接受的 `pinned-releases/v2.1-freeze.json`。

| 任务 | 路径 | 状态 |
| --- | --- | --- |
| Step 1A P2-PRECHECK 检查单 + 冷备恢复演练 | `runbooks/p2-precheck/` | 完成，演练 **PASS** |
| Step 3 Ops 控制台 V1 | `ops-console/` | 完成，自检已实跑 |
| Step 4 医药验收包 V1 | `pharma-uat/` | 完成，脚本拒绝官方 Staging |
| 交卷报告 / 哈希 / 零密钥扫描 | 本文件、`SHA256SUMS.txt`、git ls-files | 见第 6–7 节 |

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

## 3. 全量冷备恢复演练证据

实测脚本：`runbooks/p2-precheck/scripts/p2_precheck_backup_restore_drill.py`  
脱敏证据：`runbooks/p2-precheck/evidence/WAVE_V22_C1_BACKUP_RESTORE_EVIDENCE.md`（及同名 `.json`）

源库：官方隔离 Staging `knowledgeos_v21_staging` @ `127.0.0.1:55432`，容器 `knowledgeos-v21-staging-postgres`（ID `75e702c1da89`，启动于 2026-11-29 13:52:21 CST，演练前后未重启）。  
恢复目标：同一实例上新建的独立临时库 `knowledgeos_v22_c1_restore_tmp`（官方库 OID `16384` 未变）。演练结束后已 `DROP`，当前实例仅余 `knowledgeos_v21_staging` / `postgres` / `template0` / `template1`。

| 项 | 值 |
| --- | --- |
| 备份开始 / 结束 | 2026-11-30 10:42:57 CST / 2026-11-30 10:42:57 CST |
| 备份耗时 | 0.143296 秒 |
| 格式 | `pg_dump -Fc` |
| 字节数 | 165538 |
| **备份 SHA-256** | `b7f3aed4dd0453ca4009e7a810b85afe1bdba152401fac60004b943051c6dccb` |
| 宿主路径（gitignored，未入库） | `staging/.local/dumps/wave-v22-c1-knowledgeos_v21_staging-20261130T104257+0800.dump` |
| 恢复开始 / 结束 | 2026-11-30 10:43:02 CST / 2026-11-30 10:43:02 CST |
| **RTO（仅 pg_restore 墙钟）** | **0.29119 秒** |
| 目录指纹 SHA-256（源 = 恢复） | `b8de8ac8438c60d15d95ad3bad756db8a6ab36c7e93ce0fdce3c7134e8f7f614` |
| 一致性 | **通过**（51 张 public 表 count + row_md5 全部一致；`schema_migrations` 5/6/7；`ks_v7_meta`：`schema_version=7`，`schema_v7_prod_migration_authorized=false`，`formal_t01_t27_accepted=false`） |
| 官方 live 指纹 vs 预备份 | 一致（本脚本未覆盖官方库，演练窗口内亦无他方写入造成的差异） |
| 演练结束后官方健康 | Postgres healthy，Qdrant `/readyz` HTTP 200，容器 ID / StartedAt 不变 |
| 结果 | **PASS**（2026-11-30 10:43:17 CST） |

关键表行数（源 = 恢复）：`ks_v7_grant=737`，`ks_v7_security_event=109`，`ks_v7_space=87`，`ks_v7_principal=120`，`audit_events=281`，其余见 JSON 证据。

观察：`127.0.0.1:18210` 在演练前后均未监听（`curl` 退出码 7 / HTTP 0）。本包书面令禁止重挂 18210，故不作为本冷备演练失败条件。`127.0.0.1:18799` 仍有 docker 在听，本侧未触碰。

## 4. Ops 控制台 V1

路径：`ops-console/`。启动：`ops-console/start.sh`（默认 `http://127.0.0.1:18721/`，拒绝非 loopback）。凭证仅运行时读取 gitignored `staging/.env.staging` 的键存在性；探活优先 `docker exec`，页面与 API 不输出口令。

四个视图：健康探针 + 发版三元组；权限天花板与个人空间隔离矩阵；七键审计检索（CSV/JSON 导出，红色高亮拒绝记录）；冷备台账 + 双开关 0 字节熔断回退。编号说明：总览-01T「T-08 个人空间隔离」在冻结钉官方目录中对应 T-05 / T-06，官方 T-08 为八个独立动作；控制台按冻结钉展示，不发明政策。

自检：`python3 ops-console/selftest.py` 于 2026-11-30 10:50:39–10:50:40 CST 实跑，**failures=0**。日志：`runbooks/p2-precheck/evidence/OPS_CONSOLE_SELFTEST.log`。当时 18210 仍未监听，视图 1 如实降级 `knowledge-sdk-18210`，核心数据面（55432 / 16333）健康。

## 5. 医药验收包 V1

路径：`pharma-uat/`。含幂等合成灌数脚本与《15 分钟医药研发客户现场验收剧本》（正例、4 组越权红蓝实测、审计追踪、备份与熔断证明）。脚本拒绝官方库名 `knowledgeos_v21_staging` 以及本机官方端口 `127.0.0.1:55432`。本包未向官方 Staging 灌入样板。

## 6. 红线声明（本包实际未做的动作）

- 未写入 `flykingvip-cloud/knowledge-sdk` 或 `flykingvip-cloud/openbot-vp`（`product_repos_write_authorized=false`）。
- 未触碰任何外部 / 生产数据库，未在官方 Staging 上执行新的 schema 迁移或 DDL（`schema_v7_prod_migration_authorized=false`）。仅 `CREATE DATABASE` / `DROP DATABASE` 了独立临时库 `knowledgeos_v22_c1_restore_tmp`。
- 未导出或复制生产数据（`prod_data_export_by_agents=FORBIDDEN`）。备份仅针对隔离 Staging。
- 未停止、重启或拆除官方容器 `knowledgeos-v21-staging-postgres` / `knowledgeos-v21-staging-qdrant`。
- 未把 dump 恢复到 `knowledgeos_v21_staging`。
- 未重挂、启动或停止官方 18210，未触碰 18220 / 18799 / 6333。
- 未向官方 Staging 灌入 Pharma UAT 样板。
- 未打印或提交 `staging/.env.staging` 内容，未把 dump / 密钥入库，无 force-push，未改变仓库可见性，未修改冻结钉。

## 7. 交卷哈希与零密钥扫描

`SHA256SUMS.txt` 按既有模式列出本包相关已跟踪文件的 SHA-256（不含 `SHA256SUMS.txt` 自身）。`git ls-files` 零密钥扫描证明见提交说明与交卷记录：跟踪文件中无 `.env`、dump、pem、key 或 `staging/.env.staging`；该环境文件仅存在于本机且已被 gitignore。

## 8. 如何复验

```bash
# 只读复验官方 Staging 仍健康（不要拆除）
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:16333/readyz
docker inspect knowledgeos-v21-staging-postgres --format '{{.State.Health.Status}}'

# 启动控制台
ops-console/start.sh

# 再跑控制台自检
python3 ops-console/selftest.py

# 预演医药样板（写入 /tmp，不碰官方库）
python3 pharma-uat/seed/load_pharma_demo_fixtures.py --sqlite /tmp/pharma_uat_rehearsal.sqlite
```

未经新的书面令，不得把本包理解为 P2 生产迁移授权，也不得建设或切换独立 Demo-Prod 主机。
