
const $ = (sel) => document.querySelector(sel);
const clock = $("#clock");
function tick() {
  const now = new Date();
  clock.textContent = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit",
    hour12: false
  }).format(now) + " Asia/Shanghai";
}
tick();
setInterval(tick, 1000);

const views = ["health", "permissions", "audit", "backup", "nexpharma"];
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => showView(btn.dataset.view));
});

function showView(name) {
  document.querySelectorAll(".tab").forEach((btn) => btn.classList.toggle("active", btn.dataset.view === name));
  views.forEach((id) => {
    const el = document.getElementById("view-" + id);
    if (id === name) {
      el.hidden = false;
      el.classList.add("active");
      if (!el.dataset.loaded) loadView(id);
    } else {
      el.hidden = true;
      el.classList.remove("active");
    }
  });
}

async function loadView(id) {
  const el = document.getElementById("view-" + id);
  el.innerHTML = "<p>正在加载…</p>";
  try {
    if (id === "health") el.innerHTML = renderHealth(await getJSON("/api/view/health"));
    if (id === "permissions") {
      el.innerHTML = renderPermissionsShell();
      bindPermissions(el);
      await refreshPermissions(el);
    }
    if (id === "audit") {
      el.innerHTML = renderAuditShell();
      bindAudit(el);
      await refreshAudit(el);
    }
    if (id === "backup") el.innerHTML = renderBackup(await getJSON("/api/view/backup"));
    if (id === "nexpharma") {
      el.innerHTML = renderNexPharmaShell();
      bindNexPharma(el);
      await refreshNexPharma(el);
    }
    el.dataset.loaded = "1";
  } catch (err) {
    el.innerHTML = `<div class="error">加载失败：${escapeHtml(String(err))}</div>`;
  }
}

async function getJSON(url) {
  const resp = await fetch(url);
  if (!resp.ok) throw new Error("HTTP " + resp.status);
  return resp.json();
}

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
}

function badge(ok, okText, failText) {
  return `<span class="badge ${ok ? "ok" : "down"}">${ok ? okText : failText}</span>`;
}

function card(k, v) {
  return `<div class="card"><div class="k">${escapeHtml(k)}</div><div class="v">${v}</div></div>`;
}

function renderHealth(data) {
  const t = data.freeze.triple;
  const probes = data.probes;
  const pg = probes.postgres_55434 || {};
  const qd = probes.qdrant_16334_readyz || {};
  const sdkH = probes.sdk_18230_health || {};
  const sdkR = probes.sdk_18230_ready || {};
  const openbot = probes.openbot_18240 || {};
  const pgOk = pg.running && pg.health === "healthy";
  const qdOk = !!qd.ok;
  const sdkOk = !!sdkH.ok && !!sdkR.ok;
  const openbotOk = !!openbot.ok;
  const meta = (data.schema.ks_v7_meta || []).map((r) => `${r.key}=${r.value}`).join("<br>");
  const mig = (data.schema.schema_migrations || []).map((r) => `${r.version} ${r.name}`).join("<br>");
  const degraded = (data.degraded || []).length
    ? `<p>${badge(false, "", "降级：" + data.degraded.join("、"))} 冻结钉与已成功探针仍可验收。</p>`
    : `<p>${badge(true, "核心数据面全部健康", "")}</p>`;
  const gov = probes.governance_api || {};
  return `
    <h2>系统健康探针与不可变发版三元组</h2>
    <p class="note">采集时间 ${escapeHtml(data.captured_at)}。控制台版本 ${escapeHtml(String(data.console_version || "1.1"))}。冻结文件 SHA-256：<code>${escapeHtml(data.freeze.sha256)}</code></p>
    ${degraded}
    <h3>不可变发版三元组</h3>
    <div class="grid">
      ${card("knowledge-sdk", escapeHtml(t.knowledge_sdk))}
      ${card("openbot-vp", escapeHtml(t.openbot_vp))}
      ${card("postgres_schema.sql", escapeHtml(t.postgres_schema_sql_sha256))}
    </div>
    <h3>试点五组件活体探针（Daniel 5 端口锁）</h3>
    <div class="grid">
      ${card("Postgres 55434", `${badge(pgOk, pg.health || "healthy", pg.health || "down")}<br><code>${escapeHtml((pg.id || "").slice(0,12))}</code>`)}
      ${card("Qdrant 16334 /readyz", `${badge(qdOk, "HTTP " + qd.http_code, "HTTP " + qd.http_code)}`)}
      ${card("试点 SDK 18230", `${badge(sdkOk, "health " + sdkH.http_code + " / ready " + sdkR.http_code, "health " + sdkH.http_code + " / ready " + sdkR.http_code)}`)}
      ${card("试点 OpenBot 18240", `${badge(openbotOk, "HTTP " + openbot.http_code, "HTTP " + openbot.http_code)}`)}
      ${card("Ops 控制台 18721", `${badge(true, "本页即 127.0.0.1:18721", "down")}`)}
      ${card("治理接口基址", `${badge(!!gov.ok, gov.base || "", (gov.base || "") + " 离线")}<br>${escapeHtml(gov.note || "")}`)}
    </div>
    <h3>试点 Schema 锁（knowledgeos_pharma_uat）</h3>
    <div class="grid">
      ${card("ks_v7_meta", data.schema.ok ? meta : escapeHtml(data.schema.error))}
      ${card("schema_migrations", data.schema.ok ? mig : "不可用")}
    </div>
    <h3>红线与凭证加载方式</h3>
    <div class="grid">
      ${card("product_repos_write_authorized", escapeHtml(String(data.freeze.product_repos_write_authorized)))}
      ${card("schema_v7_prod_migration_authorized", escapeHtml(String(data.freeze.schema_v7_prod_migration_authorized)))}
      ${card("prod_data_export_by_agents", escapeHtml(String(data.freeze.prod_data_export_by_agents)))}
      ${card("环境文件（仅显示是否存在与键名）", `exists=${data.credentials.exists}<br>keys=${escapeHtml((data.credentials.keys_present||[]).join(", "))}`)}
    </div>
    <p class="note">${escapeHtml(data.bind_note)}</p>
  `;
}

function renderPermissionsShell() {
  return `
    <div id="perm-static"></div>
    <h3>空间已绑定知识库（GET /v2/spaces/{space_id}/kbs）</h3>
    <p class="note">SDK 离线时本区优雅降级，下方官方策略矩阵与（若可用）只读活体盘点仍可验收。本控制台只读回显，不执行绑定或解绑。</p>
    <div class="toolbar">
      <input type="text" id="perm-spaces" placeholder="space_id，逗号分隔" value="pharma_demo_space_pipeline_a_ind,pharma_demo_space_pipeline_b_cmc" style="min-width:420px">
      <button class="btn" id="perm-refresh" type="button">查询已绑定 KB</button>
    </div>
    <div id="perm-kbs">正在查询…</div>
  `;
}

function bindPermissions(el) {
  el.querySelector("#perm-refresh").addEventListener("click", () => refreshPermissions(el));
  el.querySelector("#perm-spaces").addEventListener("keydown", (e) => { if (e.key === "Enter") refreshPermissions(el); });
}

async function refreshPermissions(el) {
  const raw = (el.querySelector("#perm-spaces").value || "").trim();
  const ids = raw.split(",").map((s) => s.trim()).filter(Boolean);
  const qs = ids.map((id) => "space_id=" + encodeURIComponent(id)).join("&");
  const data = await getJSON("/api/view/permissions" + (qs ? "?" + qs : ""));
  if (!el.querySelector("#perm-static").dataset.ready) {
    el.querySelector("#perm-static").innerHTML = renderPermissionsStatic(data);
    el.querySelector("#perm-static").dataset.ready = "1";
  }
  el.querySelector("#perm-kbs").innerHTML = renderBoundKbs(data.bound_kbs || {});
}

function renderPermissionsStatic(data) {
  const inv = data.live_inventory;
  const counts = inv.ok ? Object.entries(inv.counts).map(([k,v]) => `<tr><td>${escapeHtml(k)}</td><td>${v}</td></tr>`).join("") : "";
  const spaces = inv.ok ? inv.spaces_by_type_status.map((r) => `<tr><td>${escapeHtml(r.space_type)}</td><td>${escapeHtml(r.status)}</td><td>${r.count}</td></tr>`).join("") : "";
  const agents = inv.ok ? inv.agents_by_flag.map((r) => `<tr><td>${r.deny_personal_spaces}</td><td>${r.active}</td><td>${r.count}</td></tr>`).join("") : "";
  const matrix = data.personal_space_isolation_matrix.map((r) => `<tr><td>${escapeHtml(r.actor)}</td><td>${escapeHtml(r.target)}</td><td>${escapeHtml(r.expected)}</td><td>${escapeHtml(r.layer)}</td><td><code>${escapeHtml(r.code)}</code></td><td>${escapeHtml(r.official_case)}</td></tr>`).join("");
  const titles = data.reserved_titles.map((t) => `<tr><td>${t.id}</td><td>${escapeHtml(t.zh)}</td><td>${escapeHtml(t.official_en)}</td></tr>`).join("");
  const layers = data.layers.map((l) => `<tr><td>${escapeHtml(l.id)}</td><td>${escapeHtml(l.name)}</td><td>${escapeHtml(l.english)}</td><td>${l.overridable ? "可覆盖" : "不可覆盖"}</td></tr>`).join("");
  return `
    <h2>租户 / 空间 / Agent 权限天花板与个人空间隔离</h2>
    <p class="note">${escapeHtml(data.title_mapping_note)}</p>
    <h3>五层 Fail-Closed（官方，不可覆盖）</h3>
    <table><thead><tr><th>层</th><th>名称</th><th>English</th><th>覆盖</th></tr></thead><tbody>${layers}</tbody></table>
    <h3>官方 T-08：八个相互独立的动作</h3>
    <p>${data.official_actions.map((a) => `<span class="badge ok">${escapeHtml(a)}</span>`).join(" ")}</p>
    <h3>个人空间隔离矩阵（官方 T-05 / T-06，以及 T-07、T-10）</h3>
    <table>
      <thead><tr><th>主体</th><th>目标</th><th>期望</th><th>层</th><th>拒绝码</th><th>用例</th></tr></thead>
      <tbody>${matrix}</tbody>
    </table>
    <h3>Agent 空间天花板（T-10 / Layer 4）</h3>
    <ul>${data.agent_ceiling_rules.map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul>
    <h3>官方隔离 Staging 活体盘点（只读汇总，非灌数）</h3>
    ${inv.ok ? `
      <div class="grid">
        <div class="card"><div class="k">对象计数</div><table>${counts}</table></div>
        <div class="card"><div class="k">空间类型 / 状态</div><table><thead><tr><th>类型</th><th>状态</th><th>数量</th></tr></thead><tbody>${spaces}</tbody></table></div>
        <div class="card"><div class="k">Agent deny_personal_spaces</div><table><thead><tr><th>deny_personal</th><th>active</th><th>数量</th></tr></thead><tbody>${agents}</tbody></table></div>
      </div>
    ` : `<div class="error">活体盘点失败：${escapeHtml(inv.error || "")}</div>`}
    <h3>T-01 … T-27 官方目录</h3>
    <table><thead><tr><th>编号</th><th>中文</th><th>Official English</th></tr></thead><tbody>${titles}</tbody></table>
  `;
}

function renderBoundKbs(bound) {
  const sdkOk = bound.sdk && bound.sdk.ok;
  let html = `<p>治理接口：${badge(!!sdkOk, (bound.sdk && bound.sdk.base) || "在线", ((bound.sdk && bound.sdk.base) || "SDK") + " 离线 / " + escapeHtml(bound.reason || ""))}</p>`;
  if (bound.note) html += `<p class="note">${escapeHtml(bound.note)}</p>`;
  const spaces = bound.spaces || [];
  if (!spaces.length) {
    html += `<div class="error">没有可展示的已绑定 KB（未指定 space_id 或 SDK 离线）。</div>`;
    return html;
  }
  for (const row of spaces) {
    html += `<h4>${escapeHtml(row.space_id)} ${row.ok ? badge(true, "HTTP " + (row.http_code || 200), "") : badge(false, "", escapeHtml(row.error || "失败"))}</h4>`;
    const kbs = row.kbs || [];
    if (!row.ok) continue;
    if (!kbs.length) {
      html += "<p>该空间当前没有已绑定 KB。</p>";
      continue;
    }
    html += `<table><thead><tr><th>kb_id</th><th>标题</th><th>home_space_id</th><th>archived</th><th>样板文档</th></tr></thead><tbody>`;
    for (const kb of kbs) {
      const docs = (kb.document_ids || []).map((d) => `<code>${escapeHtml(d)}</code>`).join("<br>");
      html += `<tr><td><code>${escapeHtml(kb.kb_id || "")}</code></td><td>${escapeHtml(kb.title || "")}</td><td><code>${escapeHtml(kb.home_space_id || "")}</code></td><td>${escapeHtml(String(kb.archived))}</td><td>${docs}</td></tr>`;
    }
    html += "</tbody></table>";
  }
  return html;
}

function renderAuditShell() {
  return `
    <h2>七键合规审计日志检索</h2>
    <p class="note">七键：X-V21-Tenant-Id、User-Id、Agent-Id、Trace-Id、Run-Id、Plan-Id、Policy-Generation。优先对接 <code>GET /v2/audit/events</code>（path_prefix / method / http_status），并按「空间治理 / 文档入库 / RAG 检索 / 收藏夹」分类。失败时明确降级到 <code>ks_v7_security_event</code>。403 / PERMISSION_DENIED 记录红色高亮。导出保留当前筛选条件。</p>
    <div class="toolbar">
      <input type="search" id="audit-q" placeholder="检索租户、路径、七键或关键字">
      <input type="text" id="audit-prefix" placeholder="path_prefix，例如 /v2/search">
      <select id="audit-method">
        <option value="">全部方法</option>
        <option>GET</option>
        <option>POST</option>
        <option>PUT</option>
        <option>PATCH</option>
        <option>DELETE</option>
      </select>
      <select id="audit-status">
        <option value="">全部状态</option>
        <option value="200">200</option>
        <option value="403">403</option>
        <option value="404">404</option>
      </select>
      <select id="audit-category">
        <option value="">全部分类</option>
        <option>空间治理</option>
        <option>文档入库</option>
        <option>RAG 检索</option>
        <option>收藏夹</option>
        <option>其他</option>
      </select>
      <label><input type="checkbox" id="audit-denied"> 仅看拦截 / 拒绝</label>
      <button class="btn" id="audit-search" type="button">检索</button>
      <a class="btn secondary" id="export-json" href="#">导出 JSON</a>
      <a class="btn secondary" id="export-csv" href="#">导出 CSV</a>
    </div>
    <div id="audit-api"></div>
    <div id="audit-body">正在检索…</div>
  `;
}

function auditQuery(el) {
  const q = el.querySelector("#audit-q").value;
  const prefix = el.querySelector("#audit-prefix").value;
  const method = el.querySelector("#audit-method").value;
  const status = el.querySelector("#audit-status").value;
  const category = el.querySelector("#audit-category").value;
  const denied = el.querySelector("#audit-denied").checked;
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (prefix) params.set("path_prefix", prefix);
  if (method) params.set("method", method);
  if (status) params.set("http_status", status);
  if (category) params.set("category", category);
  if (denied) params.set("denied_only", "1");
  params.set("limit", "100");
  return params;
}

function bindAudit(el) {
  const search = () => refreshAudit(el);
  el.querySelector("#audit-search").addEventListener("click", search);
  el.querySelector("#audit-q").addEventListener("keydown", (e) => { if (e.key === "Enter") search(); });
  el.querySelector("#audit-prefix").addEventListener("keydown", (e) => { if (e.key === "Enter") search(); });
}

async function refreshAudit(el) {
  const params = auditQuery(el);
  const data = await getJSON("/api/view/audit?" + params.toString());
  const apiOk = data.api && data.api.ok;
  const exportSource = apiOk ? "audit_api" : "security";
  const exportQs = params.toString() + "&source=" + exportSource;
  el.querySelector("#export-json").href = `/api/view/audit/export?format=json&${exportQs}`;
  el.querySelector("#export-csv").href = `/api/view/audit/export?format=csv&${exportQs}`;
  el.querySelector("#audit-api").innerHTML = `<p>GET /v2/audit/events：${badge(apiOk, "HTTP " + data.api.http_code, "HTTP " + data.api.http_code + "（已降级到数据表）")}；当前筛选 ${escapeHtml(JSON.stringify(data.filters || {}))}</p>`;
  const preferred = apiOk ? (data.api.events || []) : ((data.ks_v7_security_event || {}).events || []);
  const classified = data.classified || {};
  let html = "";
  html += "<h3>按类别分组（空间治理 / 文档入库 / RAG 检索 / 收藏夹）</h3>";
  for (const name of (data.categories || Object.keys(classified))) {
    const rows = classified[name] || [];
    html += `<h4>${escapeHtml(name)}（${rows.length}）</h4>`;
    html += renderEventTable(rows);
  }
  const sec = data.ks_v7_security_event;
  if (!apiOk) {
    if (!sec.ok) html += `<div class="error">ks_v7_security_event：${escapeHtml(sec.error)}</div>`;
    else html += `<p>降级数据源 ks_v7_security_event：本页拒绝 ${sec.denied_in_page} / ${sec.events.length}</p>`;
  }
  const aud = data.audit_events;
  if (aud && aud.ok) {
    html += `<h3>audit_events（本页拒绝 ${aud.denied_in_page} / ${aud.events.length}）</h3>`;
    html += `<p><a class="btn secondary" href="/api/view/audit/export?format=csv&${params.toString()}&source=audit_events">导出本表 CSV</a> <a class="btn secondary" href="/api/view/audit/export?format=json&${params.toString()}&source=audit_events">导出本表 JSON</a></p>`;
    html += `<table><thead><tr><th>时间</th><th>组织</th><th>动作</th><th>效果</th><th>原因</th><th>分类</th><th>actor / agent</th></tr></thead><tbody>`;
    for (const ev of aud.events) {
      const cls = ev.permission_denied ? "denied" : "";
      html += `<tr class="${cls}"><td>${escapeHtml(ev.occurred_at)}</td><td>${escapeHtml(ev.org_id)}</td><td>${escapeHtml(ev.action)}</td><td>${escapeHtml(ev.decision_effect)}</td><td>${escapeHtml(ev.reason_code)}</td><td>${escapeHtml(ev.category || "")}</td><td>${escapeHtml(ev.actor_id)} / ${escapeHtml(ev.agent_id)}</td></tr>`;
    }
    html += "</tbody></table>";
  }
  el.querySelector("#audit-body").innerHTML = html || "<p>没有符合筛选条件的事件。</p>";
}

function renderEventTable(events) {
  if (!events.length) return "<p>无记录。</p>";
  let html = `<table><thead><tr><th>分类</th><th>方法 / 路径</th><th>状态</th><th>decision</th><th>trace_id</th><th>七键完整</th><th>主体</th></tr></thead><tbody>`;
  for (const ev of events) {
    const cls = ev.permission_denied ? "denied" : "";
    const keys = ev.v21_keys || {};
    const trace = ev.trace_id || keys.trace_id || ev.v21_trace_id || "";
    html += `<tr class="${cls}"><td><span class="badge">${escapeHtml(ev.category || "")}</span></td><td>${escapeHtml(ev.method || "")} ${escapeHtml(ev.path || "")}</td><td>${escapeHtml(String(ev.http_status ?? ""))}</td><td>${escapeHtml(ev.decision || ev.reason_code || "")}</td><td><code>${escapeHtml(String(trace))}</code></td><td>${ev.seven_keys_complete}</td><td>${escapeHtml(ev.user_id || ev.tenant_id || ev.actor_id || "")}</td></tr>`;
  }
  html += "</tbody></table>";
  return html;
}

function renderBackup(data) {
  const L = data.ledger || {};
  const cb = data.circuit_breaker;
  const obs = cb.observed_process_or_env_file;
  const states = cb.four_states.map((s) => `<tr><td>${escapeHtml(s.label)}</td><td>${s.OPENBOT_KNOWLEDGE_SDK_V2_ENABLED}</td><td>${s.SPACE_FAVORITES_V7_ADAPTER_ENABLED}</td><td>${s.fail_closed}</td><td>${s.production_authorized ? "生产要求 / 允许停留" : "生产未授权"}</td><td>${escapeHtml(s.note)}</td></tr>`).join("");
  const ledgerHtml = data.ledger_error
    ? `<div class="error">${escapeHtml(data.ledger_error)}</div>`
    : `<div class="grid">
        ${card("演练结果", escapeHtml(L.result))}
        ${card("备份 SHA-256", escapeHtml(L.backup_sha256))}
        ${card("备份字节数", escapeHtml(String(L.backup_bytes)))}
        ${card("RTO（秒）", escapeHtml(String(L.rto_seconds)))}
        ${card("一致性", escapeHtml(String(L.consistency_pass)))}
        ${card("官方 Staging 仍健康", escapeHtml(String(L.official_still_healthy)))}
        ${card("临时库已删除", escapeHtml(String(L.temporary_still_present === false)))}
        ${card("dump 是否入库", escapeHtml(String(L.dump_committed)))}
      </div>
      <p class="note">原始 dump 保留在 gitignored 路径，控制台只展示哈希与台账，不传输 dump 字节。本包引用 Wave-V22-C1 既有证据，不在官方 Staging 上重跑恢复。</p>`;
  return `
    <h2>冷备快照台账与双开关 0 字节熔断回退</h2>
    <p>采集时间 ${escapeHtml(data.captured_at)}</p>
    <h3>Wave-V22-C1 冷备台账</h3>
    ${ledgerHtml}
    <h3>生产要求的 0 字节熔断回退</h3>
    <p>${badge(true, cb.production_required.rollback_label, "")}</p>
    <div class="grid">
      ${card("观测 OPENBOT_KNOWLEDGE_SDK_V2_ENABLED", escapeHtml(obs.OPENBOT_KNOWLEDGE_SDK_V2_ENABLED))}
      ${card("观测 SPACE_FAVORITES_V7_ADAPTER_ENABLED", escapeHtml(obs.SPACE_FAVORITES_V7_ADAPTER_ENABLED))}
      ${card("观测 EXPERIMENTAL_V3_ENABLED", escapeHtml(obs.EXPERIMENTAL_V3_ENABLED))}
      ${card("当前观测是否为 0 字节回退", escapeHtml(String(cb.observed_is_zero_byte_rollback)))}
    </div>
    <p class="note">${escapeHtml(cb.note)}</p>
    <h3>四态电路（一律 fail-closed）</h3>
    <table><thead><tr><th>状态</th><th>SDK V2</th><th>Favorites 适配器</th><th>fail-closed</th><th>生产</th><th>说明</th></tr></thead><tbody>${states}</tbody></table>
  `;
}

showView("health");


function renderNexPharmaShell() {
  return `
    <h2>灵犀 GxP 核查与跨仓全局主键时间线（QA / 药监只读核查端）</h2>
    <p class="note">严格只读职责分离（READ_ONLY_SOD）。支持直连 <code>GET \${NEXPHARMA_BASE_URL}/api/knowledge/v2/audit/export?spaceId=SPC-KRAS-G12D</code> 或本地导入 GxP 核查包，先严格校验 <code>bundleSha256</code> 与事件哈希链，再按核查角色脱敏展示 <code>CONFIDENTIAL_IP</code> 分子结构。</p>
    <div class="toolbar">
      <select id="np-mode">
        <option value="sample">内置合规样例包</option>
        <option value="live">直连灵犀 NexPharma API</option>
        <option value="file">本地 GxP 核查包路径</option>
      </select>
      <input type="text" id="np-space" value="SPC-KRAS-G12D" placeholder="spaceId">
      <select id="np-role">
        <option value="regulator_readonly">外部药监核查员（结构脱敏）</option>
        <option value="qa_compliance">内部 QA 合规官（全量元数据）</option>
        <option value="external_cro">外部 CRO（严格屏蔽 IP）</option>
      </select>
      <input type="text" id="np-trace" placeholder="按 trace_id 筛选">
      <input type="text" id="np-candidate" placeholder="按 candidate_id（如 MF-108）">
      <input type="text" id="np-bundle-path" placeholder="本地核查包 .json 绝对路径（file 模式）" style="min-width:240px">
      <button class="btn" id="np-load" type="button">加载并校验</button>
      <a class="btn secondary" id="np-export-json" href="#">导出核查报告 JSON</a>
      <a class="btn secondary" id="np-export-csv" href="#">导出时间线 CSV</a>
    </div>
    <div id="np-body">正在加载并校验 GxP 核查包…</div>
  `;
}

function bindNexPharma(el) {
  const run = () => refreshNexPharma(el);
  el.querySelector("#np-load").addEventListener("click", run);
  el.querySelector("#np-role").addEventListener("change", run);
  el.querySelector("#np-mode").addEventListener("change", run);
  el.querySelector("#np-trace").addEventListener("keydown", (e) => { if (e.key === "Enter") run(); });
  el.querySelector("#np-candidate").addEventListener("keydown", (e) => { if (e.key === "Enter") run(); });
}

async function refreshNexPharma(el) {
  const params = new URLSearchParams();
  params.set("mode", el.querySelector("#np-mode").value);
  params.set("space_id", el.querySelector("#np-space").value.trim() || "SPC-KRAS-G12D");
  params.set("role", el.querySelector("#np-role").value);
  const trace = el.querySelector("#np-trace").value.trim();
  const cand = el.querySelector("#np-candidate").value.trim();
  const bundlePath = el.querySelector("#np-bundle-path").value.trim();
  if (trace) params.set("trace_id", trace);
  if (cand) params.set("candidate_id", cand);
  if (bundlePath) params.set("bundle_path", bundlePath);

  el.querySelector("#np-export-json").href = `/api/view/nexpharma-audit/export?format=json&${params.toString()}`;
  el.querySelector("#np-export-csv").href = `/api/view/nexpharma-audit/export?format=csv&${params.toString()}`;

  const data = await getJSON("/api/view/nexpharma-audit?" + params.toString());
  el.querySelector("#np-body").innerHTML = renderNexPharmaReport(data);
}

function renderNexPharmaReport(data) {
  const integ = data.integrity || {};
  const sec = data.security_events || {};
  const secCounts = sec.counts || {};
  const dual = data.dual_track_actors || {};
  const actorCounts = dual.counts_by_actor_type || {};
  const red = data.redaction || {};
  const timelines = data.timelines || [];
  const assets = data.assets || [];

  let html = "";
  if (data.notice) {
    html += `<div class="note">${escapeHtml(data.notice)}</div>`;
  }

  html += `
    <h3>1. GxP 核查包完整性校验（bundleSha256 & 哈希链）</h3>
    <div class="grid">
      ${card("整包校验结论", badge(!!integ.valid, "完整无篡改 (VERIFIED)", "校验失败 / 疑似篡改"))}
      ${card("bundleSha256", `${badge(!!integ.bundle_sha256_valid, "匹配", "不匹配")}<br><code>${escapeHtml((integ.actual_bundle_sha256 || "").slice(0, 24))}…</code>`)}
      ${card("事件哈希链", `${badge(!!integ.entry_hashes_valid, "全部 entryHash 有效", "存在篡改事件")} · 共 ${escapeHtml(String(integ.checked_event_count || 0))} 条`)}
      ${card("核查角色与脱敏", `${escapeHtml(red.inspector_role_label || "")}<br>CONFIDENTIAL_IP 脱敏 ${escapeHtml(String(red.confidential_ip_assets_redacted || 0))} 项 / SMILES ${escapeHtml(String(red.smiles_patterns_redacted || 0))} 处`)}
    </div>
  `;
  if ((integ.errors || []).length) {
    html += `<div class="error">校验错误：${escapeHtml(integ.errors.join("；"))}</div>`;
  }
  if ((integ.warnings || []).length) {
    html += `<p class="note">提示：${escapeHtml(integ.warnings.join("；"))}</p>`;
  }

  html += `
    <h3>2. ks_v7_security_event 拦截高亮与分类统计</h3>
    <div class="grid">
      ${card("409 冻结期写入阻断", `<span class="badge down">${escapeHtml(String(secCounts.frozen_write_409 || 0))}</span>`)}
      ${card("403 跨管线越权拦截", `<span class="badge down">${escapeHtml(String(secCounts.cross_pipeline_403 || 0))}</span>`)}
      ${card("403 QA SoD 只读拦截", `<span class="badge down">${escapeHtml(String(secCounts.qa_sod_403 || 0))}</span>`)}
      ${card("403 外部 CRO 拦截", `<span class="badge down">${escapeHtml(String(secCounts.external_cro_403 || 0))}</span>`)}
    </div>
  `;
  const secEvents = sec.highlighted_events || [];
  if (secEvents.length) {
    html += `<table class="sec-highlight"><thead><tr><th>拦截分类</th><th>HTTP</th><th>eventType</th><th>主体 / 角色</th><th>目标</th><th>trace_id</th><th>摘要</th></tr></thead><tbody>`;
    for (const ev of secEvents) {
      html += `<tr class="denied"><td>${escapeHtml(ev.bucket_label)}</td><td>${escapeHtml(String(ev.http_status))}</td><td><code>${escapeHtml(ev.event_type)}</code></td><td>${escapeHtml(ev.actor)} (${escapeHtml(ev.role)})</td><td><code>${escapeHtml(ev.target_id)}</code></td><td><code>${escapeHtml(ev.trace_id)}</code></td><td>${escapeHtml(ev.summary)}</td></tr>`;
    }
    html += `</tbody></table>`;
  }

  html += `
    <h3>3. 人机双轨审计与电子签核（actor_type / agent_id / signature_meaning）</h3>
    <div class="grid">
      ${card("HUMAN（人类科学家/QA）", `<span class="badge actor-HUMAN">${escapeHtml(String(actorCounts.HUMAN || 0))}</span>`)}
      ${card("HUMAN_CONFIRMED_AGENT（人审数字人）", `<span class="badge actor-HUMAN_CONFIRMED_AGENT">${escapeHtml(String(actorCounts.HUMAN_CONFIRMED_AGENT || 0))}</span>`)}
      ${card("SYSTEM（系统/Outbox）", `<span class="badge actor-SYSTEM">${escapeHtml(String(actorCounts.SYSTEM || 0))}</span>`)}
      ${card("含电子签核语义事件", escapeHtml(String(dual.signed_event_count || 0)))}
    </div>
  `;

  html += `<h3>4. 跨仓全局主键时间线（按 trace_id 串联 OpenBot → 灵犀复核 → KnowledgeOS 入库/冻结）</h3>`;
  if (!timelines.length) {
    html += `<p>无符合筛选条件的时间线。</p>`;
  } else {
    for (const tl of timelines) {
      const gk = tl.global_keys || {};
      const cov = tl.stage_coverage || {};
      html += `<div class="timeline-card">
        <div><strong>trace_id: <code>${escapeHtml(tl.trace_id)}</code></strong> ${cov.is_complete_e2e_chain ? badge(true, "完整三段闭环", "") : badge(false, "", "部分阶段")} · 事件数 ${tl.event_count}</div>
        <div class="timeline-keys">
          <span>tenant_id=${escapeHtml(gk.tenant_id || "—")}</span>
          <span>pipeline_code=${escapeHtml(gk.pipeline_code || "—")}</span>
          <span>candidate_id=${escapeHtml(gk.candidate_id || "—")}</span>
          <span>snap_id=${escapeHtml(gk.snap_id || "—")}</span>
          <span>kb_snapshot_version=${escapeHtml(gk.kb_snapshot_version || "—")}</span>
          <span>model_version=${escapeHtml(gk.model_version || "—")}</span>
        </div>
        <table><thead><tr><th>时间</th><th>阶段</th><th>事件</th><th>HTTP</th><th>人机双轨</th><th>agent_id / 签核语义</th><th>摘要</th></tr></thead><tbody>`;
      for (const st of tl.steps || []) {
        const cls = (st.http_status === 403 || st.http_status === 409) ? "denied" : "";
        html += `<tr class="${cls}"><td><code>${escapeHtml(st.timestamp)}</code></td><td><code>${escapeHtml(st.stage)}</code></td><td><code>${escapeHtml(st.event_type)}</code></td><td>${escapeHtml(String(st.http_status))}</td><td><span class="badge actor-${escapeHtml(st.actor_type)}">${escapeHtml(st.actor_type)}</span><br>${escapeHtml(st.actor)} (${escapeHtml(st.role)})</td><td><code>${escapeHtml(st.agent_id)}</code>${st.signature_meaning ? `<br>签核：${escapeHtml(st.signature_meaning)}` : ""}</td><td>${escapeHtml(st.summary)}</td></tr>`;
      }
      html += `</tbody></table></div>`;
    }
  }

  html += `<h3>5. 受控资产与角色分级 CONFIDENTIAL_IP 脱敏视图（${assets.length}）</h3>`;
  if (assets.length) {
    html += `<table><thead><tr><th>docId / 版本</th><th>分类 / IP 级别</th><th>脱敏策略</th><th>标题</th><th>结构摘要（按角色脱敏）</th></tr></thead><tbody>`;
    for (const a of assets) {
      html += `<tr><td><code>${escapeHtml(a.docId)}@${escapeHtml(a.version)}</code></td><td>${escapeHtml(a.category)}<br><code>${escapeHtml(a.ipClassification || "INTERNAL")}</code></td><td><code>${escapeHtml(a.redaction_level || "")}</code></td><td>${escapeHtml(a.title)}</td><td>${escapeHtml(a.excerpt || a.smilesOrSeq || "—")}</td></tr>`;
    }
    html += `</tbody></table>`;
  }
  return html;
}


(async function loadPharmaComplianceV12() {
  const sumEl = document.getElementById("pharma-compliance-summary");
  const spacesEl = document.getElementById("pharma-compliance-spaces");
  if (!sumEl || !spacesEl) return;
  try {
    const res = await fetch("/api/view/pharma-compliance");
    const data = await res.json();
    const s = data.summary || {};
    sumEl.textContent = `Spaces: ${s.total_spaces || 0} | Frozen: ${s.frozen_spaces_count || 0} | SPACE_COMPLIANCE_FROZEN: ${s.space_compliance_frozen_denials || 0} | Cross-Dept Denials: ${s.cross_department_denials || 0}`;
    spacesEl.textContent = JSON.stringify({
      compliance_freeze_inventory: data.compliance_freeze_inventory,
      spaces: data.spaces,
      evidence_sha256: data.evidence_sha256
    }, null, 2);
  } catch (err) {
    sumEl.textContent = "Read-only overview unavailable";
  }
})();
