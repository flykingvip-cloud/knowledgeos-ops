# KnowledgeOS Ops 控制台 V1

面向医药企业 IT / 合规官的轻量验收原型。授权令：`AUTH-V22-PHARMA-UAT-STAGE1-LAUNCH`（Wave-V22-C1 / 总览-01T）。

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

若 18210 或 `GET /v2/audit/events` 不可用，视图 1 会明确降级，视图 3 回退到 `ks_v7_security_event` / `audit_events`；冻结钉与已成功探针仍可展示。

## 四个视图

1. **系统健康探针与不可变发版三元组** — 读取 `pinned-releases/v2.1-freeze.json`，探活 55432 / 16333 / 18210，展示 `ks_v7_meta` 与 `schema_migrations`。
2. **租户 / 空间 / Agent 权限天花板与个人空间隔离** — 官方五层 Fail-Closed、T-08 八动作、以及个人空间隔离矩阵。编号说明见界面：总览-01T 的「T-08 个人空间隔离」在冻结钉官方目录中对应 T-05 / T-06。
3. **七键合规审计检索** — 检索并红色高亮 `PERMISSION_DENIED` / 403 / deny 记录，支持 CSV / JSON 导出。
4. **冷备快照台账与双开关 0 字节熔断回退** — 读取 Wave-V22-C1 演练证据；展示生产要求的双开关关闭 + fail-closed 四态电路。控制台不改任何开关。

## 自检

```bash
python3 ops-console/selftest.py
```

自检日志写入 `runbooks/p2-precheck/evidence/OPS_CONSOLE_SELFTEST.log`。
