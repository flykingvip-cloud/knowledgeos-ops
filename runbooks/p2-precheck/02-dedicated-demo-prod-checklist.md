# 检查单 B：本地常驻演示-试点环境（Dedicated Demo-Prod）编排

**性质：** 面向「可给医药企业 IT / 合规官现场验收」的 **本地常驻演示-试点环境** 编排检查单。  
**本包不授权** 新建一台独立 Demo-Prod 主机，也不授权把医药样板数据灌入官方隔离 Staging（`knowledgeos_v21_staging` @ `127.0.0.1:55432`）。  
官方 Staging 继续只承担 P1 已接受的夹具与探针看护；Demo-Prod 若落地，必须是 **另一套** 库、卷、端口与 compose 项目名。

Wave-V22-C2 已在 [demo-prod-pilot/](demo-prod-pilot/) 落盘一键启停、巡检与离线干跑脚本，规划端口为 `25432` / `26333` / `28210` / `28721`。**本波不得实际拉起该栈。**

## 与官方隔离 Staging 的关系

| 项 | 官方隔离 Staging（已存在，须保持） | 本地常驻 Demo-Prod（脚本已落盘，本包未拉起） |
| --- | --- | --- |
| 项目名 | `knowledgeos-v21-staging` | 须使用新项目名，例如 `knowledgeos-v22-demo-prod-pilot` |
| Postgres | `127.0.0.1:55432` / 库 `knowledgeos_v21_staging` / 容器 `knowledgeos-v21-staging-postgres` | **禁止** 复用 55432 与官方卷；规划 `127.0.0.1:25432` 与独立 named volume |
| Qdrant | `127.0.0.1:16333` / 容器 `knowledgeos-v21-staging-qdrant` | **禁止** 复用 16333 与官方卷；规划 `127.0.0.1:26333` |
| 18210 网关 | 仅在书面挂起令下使用；本包不重挂 | 若需要独立网关，规划 `127.0.0.1:28210`，不得抢占 18210/18220/18799/6333/18721 |
| 数据 | P1 官方夹具，禁止灌入 Pharma UAT 样板 | 仅允许 100% 合成脱敏样板（见 `pharma-uat/` V2） |
| 拆除 | 未经书面令不得拆除 | 不得连带拆除官方 Staging |

## 编排检查单

| # | 检查项 | 要求 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| B1.1 | 独立 compose | 新项目名、新 bridge、新 named volume；禁止 bind-mount 官方数据目录 | 脚本已落盘，本波未建设运行时 | `demo-prod-pilot/docker-compose.demo-prod-pilot.yml` |
| B1.2 | 端口规划 | 仅 `127.0.0.1`；避开 55432、16333、18210、18220、18799、6333、18721、5432 | 规划 25432 / 26333 / 28210 / 28721 | 干跑日志 |
| B1.3 | 冻结钉 | 与 `v2.1-freeze.json` 当前活跃锚点一致：sdk `28cd6473…` × openbot `dace9fd9…`，schema 字节锁不变 | 本波未改冻结钉 | 控制台视图 1 / SHA256SUMS |
| B1.4 | 迁移开关 | Demo-Prod 亦不得把 `schema_v7_prod_migration_authorized` 设为 true；演示库是非生产自有库，升级须另有书面范围 | 保持 false | 冻结钉 |
| B1.5 | 双开关 | 演示默认仍建议双开关关闭 + fail-closed，以便验收「0 字节熔断回退」；若验收需要打开 Staging 式 v2，须在剧本中标明「仅演示、非生产」 | 控制台不改开关 | 视图 4 |
| B1.6 | 密钥 | 独立 gitignored env；禁止复制生产密码，禁止提交 `.env` | 仅提交 example 占位符 | `env.demo-prod-pilot.example` |
| B1.7 | 样板数据 | 只使用 `pharma-uat/` 幂等脚本；禁止使用真实企业、患者、员工数据 | V2 预置 4 份合成文档 | SQLite 预演日志 |
| B1.8 | 备份 | Demo-Prod 应有自己的冷备台账；**不得**用官方 Staging dump 充当演示数据，也不得把演示库恢复进官方库 | C2 引用 C1 官方隔离演练证据，不重跑覆盖 | WAVE_V22_C1_BACKUP_RESTORE_EVIDENCE.md |
| B1.9 | Ops 控制台 | 使用本仓 `ops-console/` V1.1，仅绑定 loopback，运行时读 env，零硬编码密钥 | 主入口仍为 18721；试点预留 28721 | 自检日志 |
| B1.10 | 验收剧本 | 走 `pharma-uat/`《15 分钟医药研发客户现场验收剧本》V2 五幕版 | 已升级 | pharma-uat/ |
| B1.11 | 与官方 Staging 并行 | 演示过程中官方 Postgres/Qdrant 保持 healthy，不被停止或覆盖 | 干跑只读核验官方仍健康 | 干跑日志 |
| B1.12 | 本波不拉起 | start.sh / stop.sh 拒绝改变运行时；仅 dryrun.sh 离线自检 | 本波未拉起 | start.sh 护栏 + 干跑日志 |

## 当前主机上已具备、可立即用于验收的替代路径

在 Demo-Prod 主机尚未获书面建设 / 拉起令之前，医药 IT / 合规官可在本机：

1. 打开 `ops-console/` V1.1（读冻结钉、探活官方 Staging、回显已绑定 KB、检索分类审计、查看冷备台账与双开关回退状态）。
2. 阅读并预演 `pharma-uat/` V2 五幕剧本与灌数脚本（默认不写入官方 Staging；脚本会拒绝官方库名与 55432 官方库）。
3. 查阅 Wave-V22-C1 `55432` 全量冷备恢复证据（SHA-256、RTO 0.29119 秒、Schema v7 一致性）。
4. 运行 `demo-prod-pilot/dryrun.sh` 核验试点编排与官方端口不冲突（不拉起）。

这 **不是** 把官方 Staging 重新定义为 Demo-Prod。

## 明确禁止

- 不得为灌数而改写官方 Staging 夹具。
- 不得停止、重启或拆除 `knowledgeos-v21-staging-postgres` / `knowledgeos-v21-staging-qdrant`。
- 不得把 Pharma 样板恢复到 `knowledgeos_v21_staging`。
- 不得将本检查单或本波脚本视为已批准长期对外服务、生产试点切流，或已经拉起常驻试点环境。
