# 常驻试点隔离编排脚本（Pharma UAT Pilot）

授权令：`AUTH-V22-PHARMA-PILOT-LIVE-LAUNCH-AND-UAT`（Wave-V22-C3 / 总览-01V）。  
对齐 Project Owner Daniel 锁定的 5 端口。本目录的 compose **只**拉起 Postgres `55434` 与 Qdrant `16334`。Pilot SDK `18230`、Pilot OpenBot `18240`、Ops 控制台 `18721` 仅记录坐标，不由本脚本绑定或启动。

官方隔离 Staging 项目 `knowledgeos-v21-staging` 与端口 `55432` / `16333` 严禁触碰。

## 与官方隔离 Staging 的端口隔离

| 角色 | 官方隔离 Staging（须保持，本包不拆） | 本试点（loopback，Daniel 5 端口锁） |
| --- | --- | --- |
| Compose 项目 | `knowledgeos-v21-staging` | `knowledgeos-pharma-pilot` |
| Postgres | `127.0.0.1:55432` / `knowledgeos_v21_staging` / 容器 `knowledgeos-v21-staging-postgres` | `127.0.0.1:55434` / `knowledgeos_pharma_uat` / 容器 `knowledgeos-pharma-pilot-postgres` |
| Qdrant HTTP | `127.0.0.1:16333` / 容器 `knowledgeos-v21-staging-qdrant` | `127.0.0.1:16334` / 容器 `knowledgeos-pharma-pilot-qdrant` |
| SDK / 治理网关 | 官方 18210（本包不重挂） | 坐标 `127.0.0.1:18230`（非本 compose 服务，由团队 A 拉起） |
| OpenBot | 官方 18220 等（本包不触碰） | 坐标 `127.0.0.1:18240`（非本 compose 服务，由团队 B 拉起） |
| Ops 控制台 | 历史探活坐标曾指向官方数据面 | 主入口 `http://127.0.0.1:18721/`（本脚本不启动） |
| 禁占端口 | 18220、18799、6333、5432 以及上表官方端口 | 不得占用 |

Schema：先核验冻结 `postgres_schema.sql` SHA-256 `30a218734fe49bc4b7625b215603f8d85a63da4742bdddfecfe0fa869d338a6e`，再调用官方 `migrations.apply`（v5）+ `upgrade_v6` + `upgrade_v7`（`owned_nonproduction=True`）。禁止自撰 DDL。`schema_v7_prod_migration_authorized` 保持 false。

## 脚本

| 文件 | 作用 |
| --- | --- |
| `start.sh` | 在令牌 `AUTH-V22-PHARMA-PILOT-LIVE-LAUNCH-AND-UAT` 下拉起 55434 / 16334；拒绝空令牌与 C2 令牌；永不指向官方项目 |
| `stop.sh` | 仅在独立停止令牌下拆除本试点项目；永不指向官方项目 |
| `patrol.sh` | 只读巡检：看护官方健康，探测试点 5 端口 |
| `apply_schema_v7.py` | 向 `knowledgeos_pharma_uat@55434` 施加冻结 Schema v7（硬拒绝 55432 / `knowledgeos_v21_staging`） |
| `dryrun.sh` / `dryrun.py` | 离线干跑自检（语法、编排 `config`、端口与名称隔离、无令牌/C2 令牌启动拒绝） |
| `docker-compose.demo-prod-pilot.yml` | 独立项目 / 网络 / 卷 / 端口 |
| `env.demo-prod-pilot.example` | 占位符示例，禁止提交真实 `.env.demo-prod-pilot` |
| `initdb/01-provision-pilot-role.sh` | 首次启动时创建 vector 扩展与 NOSUPERUSER / NOBYPASSRLS 试点角色 |

## 干跑

```bash
runbooks/p2-precheck/demo-prod-pilot/dryrun.sh
```

干跑会调用 `docker compose config`（不 `up`），并确认 `start.sh` 在无令牌或 C2 令牌下拒绝改变运行时状态。
