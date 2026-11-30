# P2-PRECHECK 常驻环境盘点与全量冷备恢复演练

授权令：`AUTH-V22-PHARMA-UAT-STAGE1-LAUNCH`（任务包 Wave-V22-C1，归档 总览-01T）。  
时区：Asia/Shanghai。

本目录是 **检查单与演练记录**，**不是**生产部署授权，也 **不是** 新建「本地常驻演示-试点环境」主机的开工令。未经后续书面令，不得对外部生产库做 Schema v7 迁移，不得拆除本机官方隔离 Staging（Postgres `127.0.0.1:55432` / Qdrant `127.0.0.1:16333`）。

## 文档

| 文件 | 用途 |
| --- | --- |
| [01-independent-production-cloud-host-checklist.md](01-independent-production-cloud-host-checklist.md) | 独立生产 / 云主机常驻部署编排检查单 |
| [02-dedicated-demo-prod-checklist.md](02-dedicated-demo-prod-checklist.md) | 本地常驻演示-试点环境（Dedicated Demo-Prod）编排检查单 |
| [scripts/p2_precheck_backup_restore_drill.py](scripts/p2_precheck_backup_restore_drill.py) | 针对官方隔离 Staging 的全量备份 + 独立临时库离线恢复实测脚本 |
| [evidence/WAVE_V22_C1_BACKUP_RESTORE_EVIDENCE.md](evidence/WAVE_V22_C1_BACKUP_RESTORE_EVIDENCE.md) | 本次实测的脱敏证据（含 SHA-256、RTO、一致性） |

## 红线（本目录全程有效）

1. `product_repos_write_authorized=false` — 不写 `knowledge-sdk` / `openbot-vp`。
2. `schema_v7_prod_migration_authorized=false` — 不触碰外部生产库，不对官方 Staging 做新迁移。
3. `prod_data_export_by_agents=FORBIDDEN` — 本演练只备份隔离 Staging，禁止导出生产数据。
4. 恢复只能进入新建的独立临时库；禁止覆盖 `knowledgeos_v21_staging`。
5. 原始 dump 只落在 gitignored 的 `staging/.local/dumps/`，入库的是哈希、耗时与核验记录。

## 复跑实测（仍只针对本机官方隔离 Staging）

```bash
python3 runbooks/p2-precheck/scripts/p2_precheck_backup_restore_drill.py
```

脚本会在结束后 `DROP` 临时库，并再次确认官方容器未被重启或拆除。
