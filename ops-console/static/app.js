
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

const views = ["health", "permissions", "audit", "backup"];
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
    if (id === "permissions") el.innerHTML = renderPermissions(await getJSON("/api/view/permissions"));
    if (id === "audit") {
      el.innerHTML = renderAuditShell();
      bindAudit(el);
      await refreshAudit(el);
    }
    if (id === "backup") el.innerHTML = renderBackup(await getJSON("/api/view/backup"));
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
  const pgOk = probes.postgres_55432.running && probes.postgres_55432.health === "healthy";
  const qdOk = probes.qdrant_16333_readyz.ok;
  const sdkOk = probes.sdk_18210_health.ok && probes.sdk_18210_ready.ok;
  const meta = (data.schema.ks_v7_meta || []).map((r) => `${r.key}=${r.value}`).join("<br>");
  const mig = (data.schema.schema_migrations || []).map((r) => `${r.version} ${r.name}`).join("<br>");
  const degraded = (data.degraded || []).length
    ? `<p>${badge(false, "", "降级：" + data.degraded.join("、"))} 冻结钉与已成功探针仍可验收。</p>`
    : `<p>${badge(true, "核心数据面全部健康", "")}</p>`;
  return `
    <h2>系统健康探针与不可变发版三元组</h2>
    <p class="note">采集时间 ${escapeHtml(data.captured_at)}。冻结文件 SHA-256：<code>${escapeHtml(data.freeze.sha256)}</code></p>
    ${degraded}
    <h3>不可变发版三元组</h3>
    <div class="grid">
      ${card("knowledge-sdk", escapeHtml(t.knowledge_sdk))}
      ${card("openbot-vp", escapeHtml(t.openbot_vp))}
      ${card("postgres_schema.sql", escapeHtml(t.postgres_schema_sql_sha256))}
    </div>
    <h3>活体探针</h3>
    <div class="grid">
      ${card("Postgres 55432", `${badge(pgOk, probes.postgres_55432.health || "healthy", probes.postgres_55432.health || "down")}<br><code>${escapeHtml((probes.postgres_55432.id || "").slice(0,12))}</code>`)}
      ${card("Qdrant 16333 /readyz", `${badge(qdOk, "HTTP " + probes.qdrant_16333_readyz.http_code, "HTTP " + probes.qdrant_16333_readyz.http_code)}`)}
      ${card("SDK 18210 /v1/health", `${badge(sdkOk, "HTTP " + probes.sdk_18210_health.http_code, "HTTP " + probes.sdk_18210_health.http_code + "（本包未重挂）")}`)}
      ${card("SDK 18210 /v1/ready", `${badge(probes.sdk_18210_ready.ok, "HTTP " + probes.sdk_18210_ready.http_code, "HTTP " + probes.sdk_18210_ready.http_code)}`)}
    </div>
    <h3>官方 Staging Schema 锁</h3>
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

function renderPermissions(data) {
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

function renderAuditShell() {
  return `
    <h2>七键合规审计日志检索</h2>
    <p class="note">七键：X-V21-Tenant-Id、User-Id、Agent-Id、Trace-Id、Run-Id、Plan-Id、Policy-Generation。主数据源为 <code>ks_v7_security_event</code>（kind 多为 v21_trace）。控制台同时尝试 GET /v2/audit/events，失败时明确降级。403 / PERMISSION_DENIED / deny 记录红色高亮。</p>
    <div class="toolbar">
      <input type="search" id="audit-q" placeholder="检索租户、路径、七键或关键字">
      <label><input type="checkbox" id="audit-denied"> 仅看拦截 / 拒绝</label>
      <button class="btn" id="audit-search" type="button">检索</button>
      <a class="btn secondary" id="export-json" href="#">导出 JSON</a>
      <a class="btn secondary" id="export-csv" href="#">导出 CSV</a>
    </div>
    <div id="audit-api"></div>
    <div id="audit-body">正在检索…</div>
  `;
}

function bindAudit(el) {
  const search = () => refreshAudit(el);
  el.querySelector("#audit-search").addEventListener("click", search);
  el.querySelector("#audit-q").addEventListener("keydown", (e) => { if (e.key === "Enter") search(); });
}

async function refreshAudit(el) {
  const q = el.querySelector("#audit-q").value;
  const denied = el.querySelector("#audit-denied").checked;
  const url = `/api/view/audit?q=${encodeURIComponent(q)}&denied_only=${denied ? 1 : 0}&limit=100`;
  const data = await getJSON(url);
  const qs = `q=${encodeURIComponent(q)}&denied_only=${denied ? 1 : 0}&limit=100&source=security`;
  el.querySelector("#export-json").href = `/api/view/audit/export?format=json&${qs}`;
  el.querySelector("#export-csv").href = `/api/view/audit/export?format=csv&${qs}`;
  const apiOk = data.api && data.api.ok;
  el.querySelector("#audit-api").innerHTML = `<p>GET /v2/audit/events：${badge(apiOk, "HTTP " + data.api.http_code, "HTTP " + data.api.http_code + "（已降级到数据表）")}</p>`;
  const sec = data.ks_v7_security_event;
  const aud = data.audit_events;
  let html = "";
  if (!sec.ok) html += `<div class="error">ks_v7_security_event：${escapeHtml(sec.error)}</div>`;
  else {
    html += `<h3>ks_v7_security_event（本页拒绝 ${sec.denied_in_page} / ${sec.events.length}）</h3><table><thead><tr><th>seq</th><th>租户</th><th>kind</th><th>方法 / 路径</th><th>七键完整</th><th>detail 摘要</th></tr></thead><tbody>`;
    for (const ev of sec.events) {
      const cls = ev.permission_denied ? "denied" : "";
      html += `<tr class="${cls}"><td>${ev.seq}</td><td>${escapeHtml(ev.tenant_id)}</td><td>${escapeHtml(ev.kind)}</td><td>${escapeHtml(ev.method || "")} ${escapeHtml(ev.path || "")}</td><td>${ev.seven_keys_complete}</td><td><code>${escapeHtml((ev.detail || "").slice(0, 220))}</code></td></tr>`;
    }
    html += "</tbody></table>";
  }
  if (!aud.ok) html += `<div class="error">audit_events：${escapeHtml(aud.error)}</div>`;
  else {
    html += `<h3>audit_events（本页拒绝 ${aud.denied_in_page} / ${aud.events.length}，含 space_boundary_denied）</h3><p><a class="btn secondary" href="/api/view/audit/export?format=csv&${qs}&source=audit_events">导出本表 CSV</a> <a class="btn secondary" href="/api/view/audit/export?format=json&${qs}&source=audit_events">导出本表 JSON</a></p>`;
    html += `<table><thead><tr><th>时间</th><th>组织</th><th>动作</th><th>效果</th><th>原因</th><th>actor / agent</th></tr></thead><tbody>`;
    for (const ev of aud.events) {
      const cls = ev.permission_denied ? "denied" : "";
      html += `<tr class="${cls}"><td>${escapeHtml(ev.occurred_at)}</td><td>${escapeHtml(ev.org_id)}</td><td>${escapeHtml(ev.action)}</td><td>${escapeHtml(ev.decision_effect)}</td><td>${escapeHtml(ev.reason_code)}</td><td>${escapeHtml(ev.actor_id)} / ${escapeHtml(ev.agent_id)}</td></tr>`;
    }
    html += "</tbody></table>";
  }
  el.querySelector("#audit-body").innerHTML = html;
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
      <p class="note">原始 dump 保留在 gitignored 路径，控制台只展示哈希与台账，不传输 dump 字节。</p>`;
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
