# 医药研发企业验收包（Pharma UAT Kit V2）

100% 合成脱敏。授权令：`AUTH-V22-PHARMA-PILOT-LIVE-LAUNCH-AND-UAT`（Wave-V22-C3 / 总览-01V）。承接 V2（Wave-V22-C2）。

## 内容

| 路径 | 说明 |
| --- | --- |
| [15分钟医药研发客户现场验收剧本.md](15分钟医药研发客户现场验收剧本.md) | 完整 5 幕实操版 |
| [seed/load_pharma_demo_fixtures.py](seed/load_pharma_demo_fixtures.py) | 幂等样板灌数脚本（含官方 Staging 防误写护栏） |
| [seed/pharma_demo_ids.py](seed/pharma_demo_ids.py) | 合成标识与 4 份样板文档正文 |

样板覆盖：`pharma_demo_corp`、管线 A（临床前/IND，含 2 份合成文档）、管线 B（机密 CMC，含 2 份合成文档）、研究员个人笔记、受限管线 A Agent、企业合规官、外部隔离租户 B、1 个新建预登记槽位 `pharma_demo_slot_preregistered_c`、1 个 detached KB `pharma_demo_kb_detached`。

## 使用（默认不写官方 Staging）

```bash
# 只打印 SQL
python3 pharma-uat/seed/load_pharma_demo_fixtures.py --sql-only

# 写入本地 sqlite 预演库（推荐；不碰官方库）
python3 pharma-uat/seed/load_pharma_demo_fixtures.py \
  --sqlite staging/.local/pharma-uat/pharma_uat_v2_rehearsal.sqlite \
  --rehearsal-log runbooks/p2-precheck/evidence/WAVE_V22_C2_SQLITE_REHEARSAL.log
```

脚本会拒绝：

- 数据库名为 `knowledgeos_v21_staging`
- 目标为 `127.0.0.1:55432` / `localhost:55432` / `::1:55432`（官方隔离 Staging 端口，无论库名）

本包 **不** 把样板灌入官方 Staging。向试点库 `knowledgeos_pharma_uat@127.0.0.1:55434` 灌数须同时提供 `PHARMA_UAT_APPLY_AUTHORIZED=AUTH-V22-PHARMA-PILOT-LIVE-LAUNCH-AND-UAT` 与 gitignored `PHARMA_UAT_ENV_FILE`。脚本继续硬拒绝 `knowledgeos_v21_staging` 与 `127.0.0.1:55432`。SQLite 预演库必须留在 gitignored 路径，不得入库。
