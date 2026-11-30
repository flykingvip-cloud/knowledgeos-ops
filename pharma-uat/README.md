# 医药研发企业验收包（Pharma UAT Kit V1）

100% 合成脱敏。授权令：`AUTH-V22-PHARMA-UAT-STAGE1-LAUNCH`（Wave-V22-C1 / 总览-01T）。

## 内容

| 路径 | 说明 |
| --- | --- |
| [15分钟医药研发客户现场验收剧本.md](15分钟医药研发客户现场验收剧本.md) | 正例、4 组越权红蓝实测、Ops 审计追踪、备份与熔断证明 |
| [seed/load_pharma_demo_fixtures.py](seed/load_pharma_demo_fixtures.py) | 幂等样板灌数脚本 |
| [seed/pharma_demo_ids.py](seed/pharma_demo_ids.py) | 合成标识清单 |

样板覆盖：`pharma_demo_corp`、管线 A（临床前/IND）、管线 B（机密 CMC）、研究员个人笔记、受限管线 A Agent、企业合规官、外部隔离租户 B。

## 使用（默认不写官方 Staging）

```bash
# 只打印 SQL
python3 pharma-uat/seed/load_pharma_demo_fixtures.py --sql-only

# 写入本地 sqlite 预演库（推荐）
python3 pharma-uat/seed/load_pharma_demo_fixtures.py --sqlite /tmp/pharma_uat_rehearsal.sqlite
```

脚本会拒绝：

- 数据库名为 `knowledgeos_v21_staging`
- 目标为 `127.0.0.1:55432`（官方隔离 Staging 端口，无论库名）

本包 **不** 把样板灌入官方 Staging，也尚未获令建设独立 Demo-Prod 主机。
