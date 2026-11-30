# 检查单 A：独立生产 / 云主机常驻部署编排

**性质：** 盘点与就绪检查单。完成本表 **不等于** 已获授权进行生产迁移、切流或开关切换。  
**当前授权状态：** `schema_v7_prod_migration_authorized=false`，`product_repos_write_authorized=false`，`prod_data_export_by_agents=FORBIDDEN`。  
**冻结钉（只读引用，本包不得改 pinned-releases/v2.1-freeze.json）：**

- knowledge-sdk `28cd6473ec241c14a4d0993116164555b60b4ced`
- openbot-vp `dace9fd9e45dd74360ec2fe5889bcc13e2b2fc0b`
- `postgres_schema.sql` 字节锁 `30a218734fe49bc4b7625b215603f8d85a63da4742bdddfecfe0fa869d338a6e`
- 历史追溯：`2028de56` / `e84809a` / `3c72ce0` / `c3ad32fb`

检查人应在「结果」列填写 是 / 否 / 不适用，并注明证据位置。未获书面令的项保持「未执行」。

## 1. 资产与责任盘点

| # | 检查项 | 要求 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| A1.1 | 独立生产主机 / 云项目已登记 | 与本机官方隔离 Staging 物理或账号隔离；不得复用 Staging 容器、卷或端口 |  |  |
| A1.2 | 责任人 | 生产变更窗口、DBA、安全与回退接口人书面确认 |  |  |
| A1.3 | 运行时组件清单 | Postgres、Qdrant、knowledge-sdk、openbot-vp、密钥托管、备份目标、观测探针 |  |  |
| A1.4 | 冻结钉一致 | 部署物 SHA 与 `pinned-releases/v2.1-freeze.json` 当前活跃锚点逐字节一致，禁止漂浮 `main` |  |  |

## 2. 网络与暴露面

| # | 检查项 | 要求 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| A2.1 | 数据面绑定 | 生产库端口不对公网开放；管理面最小暴露 |  |  |
| A2.2 | 与 Staging 隔离 | 禁止打通本机 `127.0.0.1:55432` / `16333` 作为生产依赖 |  |  |
| A2.3 | TLS 与身份 | 应用与数据库认证、TLS、服务账号最小权限已规划 |  |  |
| A2.4 | `/v3/*` | 生产 HTTP 不挂载 `/v3`；`EXPERIMENTAL_V3_ENABLED` 默认且保持 false |  |  |

## 3. Schema 锁与迁移禁令

| # | 检查项 | 要求 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| A3.1 | schema 字节锁 | 目标 `postgres_schema.sql` SHA-256 仍为 `30a21873…` |  |  |
| A3.2 | 版本目标 | 若未来获书面令升级，目标为官方入口推进至 Schema v7（`schema_migrations` 5/6/7，`ks_v7_meta.schema_version=7`） |  |  |
| A3.3 | 生产迁移开关 | 当前必须为 `schema_v7_prod_migration_authorized=false`。**本检查单不得被理解为已授权执行生产 DDL。** |  |  |
| A3.4 | 禁止发明 DDL | 不得编写或执行 Schema v8/v9，不得在生产做「热修补」表结构 |  |  |

## 4. 双开关与 0 字节熔断回退（生产默认）

| # | 检查项 | 要求 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| A4.1 | `OPENBOT_KNOWLEDGE_SDK_V2_ENABLED` | 生产必须为 false 或未设置 |  |  |
| A4.2 | `SPACE_FAVORITES_V7_ADAPTER_ENABLED` | 生产必须为 false 或未设置 |  |  |
| A4.3 | 四态熔断 fail-closed | 未授权、密钥缺失、策略代次不匹配、探活失败时一律拒绝放行，不得 fail-open |  |  |
| A4.4 | 0 字节熔断回退 | 回退态 = 双开关关闭 + fail-closed。回退 **不** 输出密钥或业务载荷，只保留开关与拒绝状态 |  |  |

## 5. 备份、密钥与审计

| # | 检查项 | 要求 | 结果 | 证据 |
| --- | --- | --- | --- | --- |
| A5.1 | 备份目标 | 生产备份路径、保留周期、加密与恢复演练责任人已登记（演练本身另需书面令） |  |  |
| A5.2 | 密钥托管 | 密钥不入库、不进镜像层、不进日志；轮换与最小权限已规划 |  |  |
| A5.3 | 7 键审计 | 生产计划对接 `X-V21-Tenant-Id / User-Id / Agent-Id / Trace-Id / Run-Id / Plan-Id / Policy-Generation` 与 `ks_v7_security_event` |  |  |
| A5.4 | 数据出境 | `prod_data_export_by_agents=FORBIDDEN`；代理不得把生产数据拷出 |  |  |

## 6. 明确禁止（当前书面令下不得勾选为「已执行」）

- 不得对生产 PostgreSQL / Qdrant 做 Schema v7 迁移或回滚。
- 不得把本机官方隔离 Staging 数据（含 dump）导入生产，也不得把生产数据导入 Staging。
- 不得在生产打开双开关或关闭 fail-closed。
- 不得 force-push、不得改变 `knowledgeos-ops` 可见性、不得把密钥提交到任何仓库。
- 不得将本检查单的完成视为 P2 生产切流批准。

## 7. 签字

| 角色 | 姓名 | 日期（Asia/Shanghai） | 结论 |
| --- | --- | --- | --- |
| 运维 / DBA |  |  | 仅完成盘点，未获生产迁移授权 |
| 安全 / 合规 |  |  |  |
| Project Owner |  |  | 待后续书面令 |
