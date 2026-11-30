# 常驻试点隔离编排脚本（Dedicated Demo-Prod Pilot）

授权令：`AUTH-V22-PHARMA-UAT-STAGE2-E2E-CLOSURE`（Wave-V22-C2 / 总览-01U）。  
**本波只落盘脚本并完成离线干跑自检，不实际拉起常驻环境。** 待三方收口及 Project Owner Daniel 书面拍板目标主机后再启动。

## 与官方隔离 Staging 的端口隔离

| 角色 | 官方隔离 Staging（须保持，本包不拆） | 本试点规划（loopback，本波不拉起） |
| --- | --- | --- |
| Compose 项目 | `knowledgeos-v21-staging` | `knowledgeos-v22-demo-prod-pilot` |
| Postgres | `127.0.0.1:55432` / `knowledgeos_v21_staging` | `127.0.0.1:25432` / `knowledgeos_v22_demo_prod_pilot` |
| Qdrant HTTP | `127.0.0.1:16333` | `127.0.0.1:26333` |
| SDK / 治理网关 | 官方 18210（本包不重挂） | 规划 `127.0.0.1:28210`（非本 compose 服务，仅预留） |
| Ops 控制台 | 主控制台 `127.0.0.1:18721` | 规划 `127.0.0.1:28721` |
| 禁占端口 | 18220、18799、6333、5432 以及上表官方端口 | 不得占用 |

## 脚本

| 文件 | 作用 |
| --- | --- |
| `start.sh` | 一键启动（本波一律拒绝，即使误设本波令牌） |
| `stop.sh` | 一键停止（本波一律拒绝；永不指向官方项目） |
| `patrol.sh` | 只读巡检：看护官方健康，探测规划端口（期望未拉起） |
| `dryrun.sh` / `dryrun.py` | 离线干跑自检（语法、编排 `config`、端口与名称隔离、启动拒绝） |
| `docker-compose.demo-prod-pilot.yml` | 独立项目 / 网络 / 卷 / 端口 |
| `env.demo-prod-pilot.example` | 占位符示例，禁止提交真实 `.env.demo-prod-pilot` |

## 干跑

```bash
runbooks/p2-precheck/demo-prod-pilot/dryrun.sh
```

日志写入 `runbooks/p2-precheck/evidence/WAVE_V22_C2_DEMO_PROD_PILOT_DRYRUN.log`。干跑会调用 `docker compose config`（不 `up`），并确认 `start.sh` / `stop.sh` 拒绝改变运行时状态。
