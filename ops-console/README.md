# KnowledgeOS Ops 控制台 V1.1

面向医药企业 IT / 合规官的轻量验收原型。授权令：`AUTH-V22-PHARMA-PILOT-LIVE-LAUNCH-AND-UAT`（Wave-V22-C3 / 总览-01V）。承接 V1.1（Wave-V22-C2 / 总览-01U）。默认试点坐标为 Daniel 5 端口锁：55434 / 16334 / 18230 / 18240 / 18721。

## 启动

仅绑定 loopback。推荐：

```bash
cd ops-console
./start.sh
# 浏览器打开 http://127.0.0.1:18721/
```

等价：

```bash
KNOWLEDGEOS_OPS_ROOT=/path/to/knowledgeos-ops \
KNOWLEDGEOS_OPS_ENV_FILE=/path/to/knowledgeos-ops/staging/.env.staging \
python3 app.py --bind 127.0.0.1 --port 18721
```

凭证只在运行时从 gitignored 的 `staging/.env.staging`（或 `KNOWLEDGEOS_OPS_ENV_FILE`）加载。控制台 **不会** 把密码、DSN 或 token 写进页面、API 或日志。本机官方 Staging 探活优先通过 `docker exec` 以容器内 `postgres` 角色只读查询，避免把口令放入命令行。

可选环境变量：

| 变量 | 作用 |
| --- | --- |
| `KNOWLEDGEOS_SDK_BASE_URL` | 治理接口基址，默认 `http://127.0.0.1:18230`（试点 SDK）。自检在线阶段会指向 Mock SDK，**不会**重挂官方 18210，也不会自行拉起 18230。 |
| `KNOWLEDGEOS_CONSOLE_SPACE_IDS` | 逗号分隔的默认 `space_id`，供视图 2 查询已绑定 KB。 |
| `KNOWLEDGEOS_SDK_TOKEN` | 可选 Bearer；只在运行时读取，绝不硬编码或回显。 |

若官方 18210 或 `GET /v2/audit/events` 不可用，视图 1 会明确降级，视图 2 在策略矩阵之外对已绑定 KB 优雅降级，视图 3 回退到 `ks_v7_security_event` / `audit_events` 并仍套用同一组筛选；冻结钉与已成功探针仍可展示。

## 四个视图

1. **系统健康探针与不可变发版三元组** — 读取 `pinned-releases/v2.1-freeze.json`，探活试点 55434 / 16334 / 18230 / 18240 / 18721，并只读附带官方 55432 / 16333 / 18210，展示试点库 `ks_v7_meta` 与 `schema_migrations`。
2. **租户 / 空间 / Agent 权限天花板与已绑定 KB** — 官方五层 Fail-Closed、T-08 八动作、个人空间隔离矩阵（T-05 / T-06），并调用 `GET /v2/spaces/{space_id}/kbs` 回显已绑定知识库；SDK 离线时降级。编号说明：总览-01T 的「T-08 个人空间隔离」在冻结钉官方目录中对应 T-05 / T-06，官方 T-08 仍为八个独立动作。
3. **七键合规审计检索** — 对接 `GET /v2/audit/events` 的 `path_prefix` / `method` / `http_status` 筛选，按「空间治理 / 文档入库 / RAG 检索 / 收藏夹」分类，红色高亮 `PERMISSION_DENIED` / 403，CSV / JSON 导出保留当前筛选条件。
4. **冷备快照台账与双开关 0 字节熔断回退** — 读取 Wave-V22-C1 演练证据（RTO 0.29119 秒）；展示生产要求的双开关关闭 + fail-closed 四态电路。控制台不改任何开关，也不在官方库上重跑恢复。

## 自检

```bash
python3 ops-console/selftest.py
```

自检同时覆盖：（a）离线降级；（b）在线 Mock SDK 双向联调（自检自行拉起并拆除 Mock，端口 `127.0.0.1:18741`，不占用官方 18210）。日志写入：

- `runbooks/p2-precheck/evidence/WAVE_V22_C2_OPS_CONSOLE_SELFTEST.log`
- `runbooks/p2-precheck/evidence/WAVE_V22_C2_SQLITE_REHEARSAL.log`
