# Wave-V22-C1 隔离 Staging 全量冷备恢复演练证据

- 授权令：`AUTH-V22-PHARMA-UAT-STAGE1-LAUNCH`（归档 总览-01T）
- 时区：Asia/Shanghai
- 结果：**PASS**
- 机器可读副本：`WAVE_V22_C1_BACKUP_RESTORE_EVIDENCE.json`

## 范围与红线

本演练仅备份本机官方隔离 Staging 数据库 `knowledgeos_v21_staging`（`127.0.0.1:55432`，容器 `knowledgeos-v21-staging-postgres`）。**不是**生产库导出。恢复目标仅为独立临时库 `knowledgeos_v22_c1_restore_tmp`，演练结束后已删除。未对官方库执行 DDL / 迁移，未拆除官方容器栈，未向官方库灌入医药验收样板数据。

| 红线 | 本演练状态 |
| --- | --- |
| `product_repos_write_authorized=false` | 未写产品仓 |
| `schema_v7_prod_migration_authorized=false` | 未触碰外部生产库，未改官方 Staging schema |
| `prod_data_export_by_agents=FORBIDDEN` | 仅备份隔离 Staging |
| 官方库不被覆盖 | 官方库 OID `16384` 前后不变 |
| 临时库已清理 | `knowledgeos_v22_c1_restore_tmp` 已 DROP |

## 备份快照

| 项 | 值 |
| --- | --- |
| 开始 | 2026-11-30 10:42:57 CST |
| 结束 | 2026-11-30 10:42:57 CST |
| 备份耗时 | 0.143296 秒 |
| 格式 | pg_dump custom (`-Fc`) |
| 宿主路径（gitignored，未入库） | `/Users/daniel/AI VP/knowledgeos-ops/staging/.local/dumps/wave-v22-c1-knowledgeos_v21_staging-20261130T104257+0800.dump` |
| 字节数 | 165538 |
| SHA-256 | `b7f3aed4dd0453ca4009e7a810b85afe1bdba152401fac60004b943051c6dccb` |

## 离线恢复与 RTO

| 项 | 值 |
| --- | --- |
| 临时库 | `knowledgeos_v22_c1_restore_tmp`（同一实例，非官方库名） |
| 恢复开始 | 2026-11-30 10:43:02 CST |
| 恢复结束 | 2026-11-30 10:43:02 CST |
| **RTO（仅 pg_restore 墙钟）** | **0.29119 秒** |
| pg_restore | `--no-owner --no-acl --exit-on-error`，退出码 0 |

## Schema v7 一致性

预备份指纹目录 SHA-256：`b8de8ac8438c60d15d95ad3bad756db8a6ab36c7e93ce0fdce3c7134e8f7f614`  
恢复库指纹目录 SHA-256：`b8de8ac8438c60d15d95ad3bad756db8a6ab36c7e93ce0fdce3c7134e8f7f614`  
一致性： **通过**

`schema_migrations`：5 `schema-v5`, 6 `schema-v6-nonproduction`, 7 `schema-v7-core-isolation-branch`

`ks_v7_meta`：`schema_version=7`，`schema_v7_prod_migration_authorized=false`，`formal_t01_t27_accepted=false`。

| 表 | 源库行数 | 恢复库行数 | 源库行校验 MD5 | 结论 |
| --- | ---: | ---: | --- | --- |
| `schema_migrations` | 3 | 3 | `302d54f1f4c9d8969c7130f398484c0a` | 一致 |
| `ks_v7_meta` | 3 | 3 | `e8abc56c467e12a4cb87ff20c1e8566c` | 一致 |
| `ks_v7_agent_profile` | 20 | 20 | `c8ce01fc4defc71fbd6f7eb7ca43076a` | 一致 |
| `ks_v7_asset` | 83 | 83 | `23040dce718783260493cef8c1293444` | 一致 |
| `ks_v7_deny` | 1 | 1 | `6fdb5f93d310903dc20e71d306c49341` | 一致 |
| `ks_v7_external` | 18 | 18 | `b596a1c4433641cea19d3a7ff64bfd14` | 一致 |
| `ks_v7_favorite` | 38 | 38 | `a9a0809a05163e6acb977d1c88f29bf8` | 一致 |
| `ks_v7_grant` | 737 | 737 | `dc8f6f7699d00ee093852e9badc33fd4` | 一致 |
| `ks_v7_handover` | 1 | 1 | `1d9cf0fe6f9b4699c44cb4c78019d01c` | 一致 |
| `ks_v7_handover_approval` | 2 | 2 | `c4a596e55c48ad835e3859b1b2fd357a` | 一致 |
| `ks_v7_kb` | 106 | 106 | `3d248c7cd523d0eabf5957c2c2c50d05` | 一致 |
| `ks_v7_meta` | 3 | 3 | `e8abc56c467e12a4cb87ff20c1e8566c` | 一致 |
| `ks_v7_org_team` | 38 | 38 | `64be8c959bee54fcbbb3f40255e71906` | 一致 |
| `ks_v7_outbox` | 5 | 5 | `ba6a686cbaab993851ba0768930eea7f` | 一致 |
| `ks_v7_principal` | 120 | 120 | `9b4966af2892f368a564758d7b2f8ff5` | 一致 |
| `ks_v7_security_event` | 109 | 109 | `2deb2085ed054df9df8fb24a77f3f79b` | 一致 |
| `ks_v7_share` | 19 | 19 | `ff09033a70fce13723dbbd467bf8f909` | 一致 |
| `ks_v7_space` | 87 | 87 | `c483222485822296df185496c3fa71e7` | 一致 |
| `ks_v7_space_member` | 146 | 146 | `4c4e9acf3fe8d91c113e2539d3df9ad4` | 一致 |
| `ks_v7_tenant` | 22 | 22 | `08de39bed5ff5fe365864c405e5bd258` | 一致 |
| `ks_v7_tombstone` | 0 | 0 | `empty` | 一致 |
| `knowledge_bases` | 8 | 8 | `e650304fd30a41a8d11e4d4db0154ccf` | 一致 |
| `kb_members` | 11 | 11 | `aa287a2dcaf22eb20ca4a599dae46e51` | 一致 |
| `identity_principals` | 13 | 13 | `832eac93b577744b65a5dbb06b872c08` | 一致 |
| `documents` | 2 | 2 | `9da475108d215066f68ddbfc679d74df` | 一致 |
| `document_versions` | 2 | 2 | `09784d5d643cfb16e56efba06074bbfd` | 一致 |
| `resource_directory` | 15 | 15 | `c93dbb376b4e2f7d94d53cb5d0226947` | 一致 |
| `audit_events` | 281 | 281 | `a72a8e3731e9721013a007a75302538a` | 一致 |
| `replay_nonces` | 48 | 48 | `fcb6582000ea3342ad39991c4b4e1af3` | 一致 |

完整 51 张 public 表的逐表 `count` + `row_md5` 见 JSON 证据。

## 官方 Staging 演练前后健康

| 探针 | 演练前 | 演练后 |
| --- | --- | --- |
| Postgres 容器健康 | healthy | healthy |
| Postgres 容器 ID 不变 | — | 是 |
| `pg_isready` | ok | ok |
| Qdrant 容器健康 | healthy | healthy |
| Qdrant `/readyz` | HTTP 200 | HTTP 200 |
| SDK `127.0.0.1:18210 /v1/health` | HTTP 0 | HTTP 0 |
| 官方库 OID | 16384 | 16384 |

说明：本拍令未授权重挂 18210。若 18210 未监听，属观察结果，不作为本冷备演练失败条件。

官方库 live 指纹与预备份指纹比较（用于证明未被本脚本覆盖；若期间存在他方写入，差异将如实记录）：**一致**。
