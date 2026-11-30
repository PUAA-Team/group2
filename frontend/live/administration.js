import { ACTIONS, badge, batchLimitField, btn, can, card, clientAgent, cursorPager, date, dsPageHeader, e, fieldsInfo, icon, input, link, options, pageHeader, pager, QUOTAS, raw, select, table, tag, TASKS, toolbar } from "./components.js?v=stage58-5";
import { actionLabel } from "./labels.js?v=stage58-5";
import { formatSize } from "./pages/assets.js?v=stage58-5";
import { extraJobView, jobTabs, renderExtraJobs } from './admin-workflows.js?v=stage58-5';
import { filterControls, auditExport } from './query-controls.js?v=stage58-5';

const catalogs = { "/admin/data": "datasets", "/admin/models": "models", "/admin/jobs": "jobs", "/admin/audit": "audit" };
const titles = { datasets: "数据管理", models: "模型管理", jobs: "作业管理", audit: "操作记录" };
const kinds = { train: "训练", evaluate: "评估", service: "在线服务" };
const states = { draft: "草稿", queued: "排队中", preparing: "准备中", running: "运行中", ready: "运行中", stopping: "停止中", stopped: "已停止", cancelled: "已取消", succeeded: "已完成", failed: "失败" };
const capabilities = { text: "文本", vision: "视觉", json: "结构化输出" };
export const isManagementPage = path => !!catalogs[path] || ["/admin/stats", "/admin/settings"].includes(path);
const spaceFilter = ctx => `<select class="select filter-select" data-query-filter="space" aria-label="工作空间筛选">${options([["", "全部工作空间"], ...ctx.workspaces.map(item => [item.id, item.name])], ctx.params?.get("space") || "")}</select>`;

export async function loadManagement(api, ctx, signal) {
  // 审计对象类型下拉改由后端下发（stage 33-1，32-3 残留）：26-2 的后端
  // 清单此前只在 32-3 已删的死分支里拉取，管理端审计页一直走内置回落；
  // 本轮在 loadManagement 里接通，live/ 与 web 共用同一处。
  // 非审计管理页不取该接口，顺带清掉上次审计页留下的旧值。
  if (catalogs[ctx.path] !== "audit") ctx.auditObjectTypes = null;
  const query = new URLSearchParams({ page: ctx.page || 1, page_size: 20, q: ctx.q || "" });
  for (const key of ["space", "status", "job_kind", 'task_type', 'creator', 'created_from', 'created_to', 'action', 'object_type']) if (ctx.params.get(key)) query.set(key, ctx.params.get(key));
  // 审计列表改游标分页（stage 31-2，29-5 残留）：游标只在第 2 页及以后随请求带上，
  // 且只认 URL 的 cursor 参数；回到第 1 页（筛选/搜索都会把 page 置 1）时不带游标、
  // 清空上一页栈（ctx.auditCursors），从头取数，避免陈旧游标与新筛选条件错位。
  const auditCursor = catalogs[ctx.path] === "audit" && (ctx.page || 1) > 1 ? ctx.params.get("cursor") || "" : "";
  if (auditCursor) query.set("cursor", auditCursor);
  else ctx.auditCursors = [];
  // 审计页没有游标时按第 1 页取数：page 只作显示页码，避免手动改 URL 的 page
  // 与实际取到的第 1 页数据错位。
  if (catalogs[ctx.path] === "audit" && !auditCursor) query.set("page", 1);
  if (extraJobView(ctx)) return api.request(`/admin/workflow-catalog/${ctx.params.get('job_view')}?${query}`, { signal });
  if (ctx.path === "/admin/stats") return (await api.request(`/admin/statistics?${query}`, { signal })).data;
  if (ctx.path === "/admin/settings") {
    const [settings, connections, groups] = await Promise.all([
      api.request("/admin/settings", { signal }),
      api.request("/admin/model-connections", { signal }),
      ctx.session.access.actions.includes("groups.manage") ? api.all("/admin/groups", signal) : Promise.resolve([]),
    ]);
    ctx.groups = groups;
    return { settings: settings.data, connections: connections.data };
  }
  if (catalogs[ctx.path] === "audit") {
    // 进管理端审计页时与列表并行取对象类型清单（stage 33-1，32-3 残留）：
    // 结果存入 ctx.auditObjectTypes 供筛选弹窗的对象类型下拉使用（见
    // query-controls.js 的 auditObjectTypes）；接口失败置 null 回落内置
    // 清单，不阻塞审计列表加载。
    const [catalog] = await Promise.all([
      api.request(`/admin/asset-catalog/audit?${query}`, { signal }),
      api.request("/admin/audit-object-types", { signal })
        .then(result => { ctx.auditObjectTypes = result.data; })
        .catch(() => { ctx.auditObjectTypes = null; }),
    ]);
    return catalog;
  }
  return api.request(`/admin/asset-catalog/${catalogs[ctx.path]}?${query}`, { signal });
}

function trendChart(rows) {
  const values = rows.map(row => row.train + row.evaluate + row.service), max = Math.max(1, ...values);
  return `<div class="console-trend"><svg width="100%" height="210" role="img" aria-label="最近14天作业创建数量">${[...new Set([0, Math.ceil(max / 2), max])].map(value => `<line x1="36" y1="${170 - value / max * 130}" x2="96%" y2="${170 - value / max * 130}" stroke="#e3e5e8"/><text x="28" y="${175 - value / max * 130}" text-anchor="end">${value}</text>`).join("")}${values.map((value, i) => `<rect x="${12 + i * 6}%" y="${170 - value / max * 130}" width="3%" height="${value / max * 130}" rx="2" fill="#51768d"><title>${e(rows[i].date)}：${value}</title></rect>`).join("")}<text x="12%" y="199">${e(rows[0]?.date || "")}</text><text x="96%" y="199" text-anchor="end">${e(rows.at(-1)?.date || "")}</text></svg></div>`;
}

function resourcePanel(data) {
  const r = data.resources;
  if (!r) return '';
  const stages = { artifact_upload: '产物上传', input_transfer: '输入传输', model_loading: '模型加载', preparing: '准备', training: '训练', evaluation: '评估', inference: '推理', unreported: '未报告阶段' };
  return '<div class="section-heading"><h2>文件与执行</h2></div>' +
    `<section class="console-summary console-summary-four">${[
      ['文件存储', r.storage_bytes == null ? '—' : `${(r.storage_bytes / 1048576).toFixed(2)} MiB`],
      ['GPU 预留时长', r.gpu_reserved_seconds == null ? '—' : `${(r.gpu_reserved_seconds / 3600).toFixed(3)} 小时`],
      ['已确认智能请求', r.confirmed_assistant_requests ?? '—'],
      ['已报告 Token', r.reported_assistant_tokens ?? '—'],
    ].map(([label, value]) => `<div><span>${label}</span><strong>${e(value)}</strong></div>`).join('')}</section>` +
    (Object.keys(data.failure_stages || {}).length ? '<div class="section-heading"><h2>失败阶段</h2></div>' + fieldsInfo(Object.entries(data.failure_stages).map(([key, count]) => [stages[key] || key, e(count)])) : '');
}

export function renderManagement(ctx) {
  if (extraJobView(ctx)) return renderExtraJobs(ctx, spaceFilter(ctx));
  if (ctx.path === "/admin/settings") return renderSettings(ctx);
  if (ctx.path === "/admin/stats") {
    const data = ctx.data, counts = data.counts || {};
    return pageHeader("统计面板", "", btn("刷新", "refresh")) + `<div class="toolbar">${spaceFilter(ctx)}${filterControls(ctx)}</div><section class="console-summary console-summary-six">${[["用户", "users"], ["数据集", "datasets"], ["模型", "models"], ["全部作业", "jobs"], ["运行中", "active"], ["失败作业", "failed"]].filter(([, key]) => counts[key] !== null).map(([label, key]) => `<div><span>${label}</span><strong>${counts[key] ?? "—"}</strong></div>`).join("")}</section><div class="console-detail-grid">${card(`<div class="card-header"><h2>作业趋势</h2></div>${trendChart(data.trend || [])}`)}${card(`<div class="card-header"><h2>作业状态</h2></div>${Object.keys(data.states || {}).length ? fieldsInfo(Object.entries(data.states || {}).map(([state, count]) => [states[state] || state, e(count)])) : '<div class="empty-state">暂无作业状态统计</div>'}`)}</div>${resourcePanel(data)}<div class="section-heading"><h2>工作空间</h2></div>${table(["工作空间", "作业数"], (data.workspaces || []).map(item => [item.name, item.jobs]), "暂无工作空间")}`;
  }
  const kind = catalogs[ctx.path], data = ctx.data.data || [];
  const jobFilters = kind === "jobs" ? `<select class="select filter-select" data-query-filter="job_kind" aria-label="作业类型">${options([["", "全部类型"], ...Object.entries(kinds)], ctx.params.get("job_kind") || "")}</select><select class="select filter-select" data-query-filter="status" aria-label="作业状态">${options([["", "全部状态"], ...Object.entries(states)], ctx.params.get("status") || "")}</select>` : ['datasets', 'models'].includes(kind) ? `<select class="select filter-select" data-query-filter="status" aria-label="归档状态">${options([['', '全部资产'], ['active', '未归档'], ['archived', '已归档']], ctx.params.get('status') || '')}</select>` : kind === 'audit' ? `<select class="select filter-select" data-query-filter="status" aria-label="操作结果">${options([['', '全部结果'], ['success', '成功'], ['failure', '失败']], ctx.params.get('status') || '')}</select>` : "";
  const heads = kind === "audit" ? ["时间", "操作", "操作者", "工作空间", "目标", "结果", '错误码', '请求编号'] : kind === "jobs" ? ["作业", "类型", "工作空间", "创建人", "状态", "资源", "创建时间", "操作"] : ["名称", "任务", "工作空间", "创建人", "最新版本", ...(kind === "datasets" ? ["样本数"] : ["训练器"]), '状态', '存储', "创建时间"];
  const rows = data.map(item => {
    if (kind === "audit") return [date(item.created_at), actionLabel(item.action), item.actor_name, item.workspace_name, raw(`<span class="live-source" title="${e(item.target_id)}">${e(item.target_id)}</span>`), raw(badge(item.result === "success" ? "已保存" : item.result === "partial" ? "部分完成" : "失败") + (item.result === "partial" && Number.isInteger(item.exported_rows) ? `（已导出 ${item.exported_rows} 行）` : "")), item.error_code || '—', raw(`<span class="live-source" title="${e(item.request_id || '')}">${e(item.request_id || '—')}</span>`)];
    const href = kind === "jobs" ? `/runs/${item.id}?workspace=${item.workspace_id}` : `/${kind}/${item.id}?workspace=${item.workspace_id}`;
    if (kind === "jobs") {
      const op = ["draft", "queued", "preparing", "running", "ready"].includes(item.status)
        ? btn(["draft", "queued"].includes(item.status) ? "取消" : "停止", "admin-job-stop", `${item.workspace_id}:${item.id}`)
        : ["succeeded", "failed", "stopped", "cancelled"].includes(item.status)
          ? btn("重跑", "admin-job-retry", `${item.workspace_id}:${item.id}`)
          : "—";
      return [raw(link(item.name, href)), raw(tag(kinds[item.kind])), item.workspace_name, item.actor_name, raw(badge(states[item.status] || item.status)), raw(tag(item.device_kind === "cuda" ? "GPU" : "CPU")), date(item.created_at), raw(`<div class="live-row-actions">${op}</div>`)];
    }
    return [raw(link(item.name, href)), raw(tag(TASKS[item.task_type])), item.workspace_name, item.actor_name, kind === "datasets" ? item.latest_version ? `v${item.latest_version.number}` : "—" : item.latest_version?.version || "—", kind === "datasets" ? item.latest_version?.sample_count ?? "—" : item.trainer_id, raw(badge(item.archived ? '已归档' : '正常')), `${((item.storage_bytes || 0) / 1024).toFixed(1)} KiB`, date(item.created_at)];
  });
  const types = ['datasets', 'models'].includes(kind) ? `<select class="select filter-select" data-query-filter="task_type" aria-label="任务类型">${options([['', '全部任务'], ...Object.entries(TASKS)], ctx.params.get('task_type') || '')}</select>` : '';
  const hasFilter = ctx.q || ["space", "status", "job_kind", "task_type", "creator", "created_from", "created_to", "action", "object_type"].some(key => ctx.params?.get(key));
  const emptyByKind = { audit: "暂无操作记录", jobs: "暂无作业", datasets: "暂无数据集", models: "暂无模型" };
  const filteredEmptyByKind = { audit: "没有符合筛选条件的操作记录", jobs: "没有符合筛选条件的作业", datasets: "没有符合筛选条件的数据集", models: "没有符合筛选条件的模型" };
  // 58-4 管理端页大改：审计列表由八列表格改为时间线（与 58-2 总览页近期
  // 操作时间线同款、带左侧竖线）：每条 = 结果色点（成功绿/部分完成琥珀/
  // 失败红）+ 操作标签与结果徽标 + 操作者 · 工作空间 · 时间 + 目标/
  // 错误码/请求编号（缺失字段不写“—”占位，直接省略）；筛选栏收进
  // .ds-filter-bar 白底横条，游标翻页器与空态文案口径不变。
  // 注意：actionLabel 对未知操作代码原样返回代码本身，须经 e() 转义
  // （旧表格走 table() 自动转义，时间线是手写拼接）。
  if (kind === "audit") {
    const items = data.map(item => {
      const tone = item.result === "success" ? "is-ok" : item.result === "partial" ? "is-partial" : "is-bad";
      const resultLabel = item.result === "success" ? "已保存" : item.result === "partial" ? "部分完成" : "失败";
      const partialNote = item.result === "partial" && Number.isInteger(item.exported_rows) ? `（已导出 ${item.exported_rows} 行）` : "";
      const target = item.target_id || item.error_code || item.request_id
        ? `<div class="ds-audit-target">${item.target_id ? `目标 <span class="live-source" title="${e(item.target_id)}">${e(item.target_id)}</span>` : ""}${item.error_code ? ` · 错误码 ${e(item.error_code)}` : ""}${item.request_id ? ` · 请求 <span class="live-source" title="${e(item.request_id)}">${e(item.request_id)}</span>` : ""}</div>` : "";
      return `<li class="ds-audit-item ${tone}"><span class="ds-audit-dot" aria-hidden="true"></span><div class="ds-audit-body">` +
        `<div class="ds-audit-title"><strong>${e(actionLabel(item.action))}</strong>${badge(resultLabel)}${partialNote}</div>` +
        `<div class="ds-audit-meta">${e(item.actor_name)} · ${e(item.workspace_name)} · ${date(item.created_at)}</div>${target}</div></li>`;
    });
    const body = items.length ? `<ol class="ds-audit-timeline">${items.join("")}</ol>`
      : `<div class="empty-state"><div class="empty-icon">${icon("data", 24)}</div><h3>${hasFilter ? filteredEmptyByKind.audit : emptyByKind.audit}</h3></div>`;
    return dsPageHeader("操作记录", "最新操作在前，按时间倒序", auditExport(ctx)) +
      `<div class="ds-filter-bar">${toolbar(ctx.q, spaceFilter(ctx) + jobFilters + types + filterControls(ctx), "搜索操作")}</div>` +
      body + cursorPager(ctx.data.pagination);
  }
  return pageHeader(titles[kind], '', kind === 'audit' ? auditExport(ctx) : '') + (kind === 'jobs' ? jobTabs(ctx) : '') + toolbar(ctx.q, spaceFilter(ctx) + jobFilters + types + filterControls(ctx), kind === "audit" ? "搜索操作" : "搜索名称") + table(heads, rows, hasFilter ? filteredEmptyByKind[kind] : emptyByKind[kind]) + (kind === "audit" ? cursorPager(ctx.data.pagination) : pager(ctx.data.pagination));
}

function renderSettings(ctx) {
  const config = ctx.data.settings;
  const defaultGroup = ctx.groups?.find(g => g.id === config.default_group_id)?.name || (config.default_group_id || "未分组");
  const connections = ctx.data.connections || [];
  const health = item => !item.active ? "停用" : item.health.status === "available" ? "连接成功" : item.health.status === "failed" ? "连接失败" : "未测试";
  const connStats = [["连接总数", connections.length], ["已启用", connections.filter(item => item.active).length],
    ["连接成功", connections.filter(item => item.active && item.health.status === "available").length],
    ["连接失败", connections.filter(item => item.active && item.health.status === "failed").length]];
  return pageHeader("系统设置", "", btn("修改设置", "modal", "settings-edit", "primary")) +
    card(`<div class="card-header"><h2>平台设置</h2></div>${fieldsInfo([["平台名称", e(config.platform_name)], ["邀请注册", tag(config.invitations_enabled ? "开启" : "关闭")], ["开放注册", tag(config.self_registration_enabled ? "开启" : "关闭")], ["默认注册用户组", e(defaultGroup)]])}`) +
    `<div class="section-heading"><h2>用量限制</h2></div><section class="live-stat-strip">${[["全局并发上限", e(config.global_concurrent_jobs)], ["单文件上限", `${config.max_upload_mib} MiB`], ["样本数上限", e(config.max_samples)]].map(([label, value]) => `<div><span>${label}</span><strong>${value}</strong></div>`).join("")}</section>` +
    `<div class="section-heading"><h2>大模型连接</h2>${btn("新增连接", "modal", "connection-new", "primary")}</div>` +
    `<section class="live-stat-strip">${connStats.map(([label, value]) => `<div><span>${label}</span><strong>${value}</strong></div>`).join("")}</section>` +
    table(["连接", "服务地址", "模型", "能力", "凭据", "状态", "操作"], connections.map(item => [raw(`<span class="live-source" title="${e(item.name)}">${e(item.name)}</span>`), raw(`<span class="live-source" title="${e(item.endpoint)}">${e(item.endpoint)}</span>`), item.model, raw(item.capabilities.map(capability => tag(capabilities[capability])).join(" ")), raw(tag(item.credential_set ? "已配置" : "未配置")), raw(badge(health(item))), raw(`<div class="live-row-actions">${btn("配置", "admin-edit-connection", item.id)}${btn("测试连接", "admin-test-connection", item.id, "secondary", !item.active)}</div>`) ]), "暂无大模型连接");
}

export function administrationDialog(modal, ctx) {
  const item = modal.item || {};
  if (modal.kind === "settings-edit") {
    const config = ctx.data.settings;
    return { title: "平台设置", fields: input("平台名称", "platform_name", config.platform_name, 'required maxlength="40"') + `<div class="live-field-grid">${input("全局并发上限", "global_concurrent_jobs", config.global_concurrent_jobs, 'required type="number" min="1" max="100"')}${input("单文件上限 / MiB", "max_upload_mib", config.max_upload_mib, 'required type="number" min="1" max="10"')}${input("单版本样本上限", "max_samples", config.max_samples, 'required type="number" min="2" max="10000"')}</div>` +
      select("开放注册默认用户组", "default_group_id", options([["", "未分组"], ...(ctx.groups || []).map(group => [group.id, group.name])], config.default_group_id || "")) +
      `<label class="check-item"><input type="checkbox" name="invitations_enabled" ${config.invitations_enabled ? "checked" : ""}/>允许邀请注册</label>` +
      `<label class="check-item"><input type="checkbox" name="self_registration_enabled" ${config.self_registration_enabled ? "checked" : ""}/>允许开放自由注册</label>` };
  }
  if (["connection-new", "connection-edit"].includes(modal.kind)) return { title: item.id ? "配置大模型连接" : "新增大模型连接", fields: input("连接名称", "name", item.name || "", 'required maxlength="100"') + input("API基础地址", "endpoint", item.endpoint || "", 'required type="url" maxlength="1000" placeholder="https://example.com/v1"') + input("模型名称", "model", item.model || "", 'required maxlength="200"') + input(item.id ? "更换API密钥" : "API密钥", "secret", "", `type="password" autocomplete="new-password" maxlength="512" ${item.id ? "" : "required"}`) + `<fieldset class="live-check-field"><legend>模型能力</legend><div class="live-checks">${Object.entries(capabilities).map(([key, label]) => `<label><input type="checkbox" name="capabilities" value="${key}" ${(item.capabilities || ["text"]).includes(key) ? "checked" : ""}/>${label}</label>`).join("")}</div></fieldset><label class="check-item"><input type="checkbox" name="active" ${item.active !== false ? "checked" : ""}/>启用连接</label>` + (item.health?.message ? `<div class="notice">${e(item.health.message)}</div>` : "") };
  if (modal.kind === "invite-new") return { title: "邀请成员注册", fields: select("工作空间", "workspace_id", options(ctx.workspaces.map(space => [space.id, space.name]), ctx.workspace?.id), "required") + select("用户组", "group_id", options([["", "未分组"], ...ctx.groups.map(group => [group.id, group.name])])) + select("空间角色", "role", options([["editor", "编辑者"], ["viewer", "查看者"]])) + input("有效天数", "days", 3, 'required type="number" min="1" max="7"'), submit: "生成邀请" };
  if (["password-own", "password-reset"].includes(modal.kind)) return { title: modal.kind === "password-own" ? "修改密码" : `重置密码：${item.display_name}`, fields: (modal.kind === "password-own" ? input("原密码", "current_password", "", 'required type="password" autocomplete="current-password"') : "") + input("新密码", "password", "", 'required type="password" minlength="12" maxlength="256" autocomplete="new-password"') + input("确认密码", "confirm", "", 'required type="password" minlength="12" maxlength="256" autocomplete="new-password"') };
  if (modal.kind === "profile") return { title: "个人资料", fields: fieldsInfo([["账号", e(ctx.session.user.account)]]) + input("姓名", "display_name", ctx.session.user.display_name, 'required maxlength="100"') };
  if (modal.kind === "workspace-edit") return { title: "修改空间名称", fields: input("空间名称", "name", ctx.workspace.name, 'required maxlength="100"') };
  if (modal.kind === "workspace-invite") return { title: "生成空间邀请", fields: select("空间角色", "role", options([["editor", "编辑者"], ["viewer", "查看者"]])) + input("有效天数", "days", 7, 'required type="number" min="1" max="30"') + input("最大使用次数（留空不限）", "max_uses", "", 'type="number" min="1" max="1000"') + `<label class="check-item"><input type="checkbox" name="require_approval"/>加入需要管理员/所有者审核</label>`, submit: "生成邀请" };
  if (modal.kind === "workspace-join") return { title: "通过邀请码加入空间", fields: input("空间邀请码", "code", item.code || "", 'required minlength="12" maxlength="200" autocomplete="off"'), submit: "加入" };
  if (modal.kind === "workspace-delete") return { title: "删除工作空间", fields: `<div class="notice">删除前需已清空空间内所有节点、任务、项目、模型和数据集。空间目录下的存储文件将一并从磁盘清除，不可恢复。</div>` + input(`请输入「${ctx.workspace.name}」确认删除`, "confirm_name", "", 'required maxlength="100"'), submit: "确认删除" };
  if (modal.kind === "member-remove") return { title: "移除空间成员", fields: fieldsInfo([["成员", e(item.display_name)], ["账号", e(item.account)]]), submit: "确认移除" };
  if (modal.kind === "session-revoke-confirm") return { title: "踢出会话", fields: `<div class="notice">踢出后该会话立即失效，对方需重新登录；当前会话不可踢出。</div>` + fieldsInfo([["用户", e(item.user_display_name)], ["账号", e(item.user_account)], ["登录时间", date(item.created_at)], ["客户端 IP", e(item.client_ip || "—")], ["客户端标识", clientAgent(item.client_agent)]]) + `<label class="check-item"><input type="checkbox" name="confirm_revoke" required/>我已知晓：踢出后该会话将立即失效</label>`, submit: "确认踢出" };
  if (modal.kind === "session-revoke-own-confirm") return { title: "退出该设备", fields: `<div class="notice">退出后该设备上的会话立即失效，需重新登录。</div>` + fieldsInfo([["登录时间", date(item.created_at)], ["最后活跃", date(item.last_active_at)], ["客户端 IP", e(item.client_ip || "—")], ["客户端标识", clientAgent(item.client_agent)]]) + `<label class="check-item"><input type="checkbox" name="confirm_revoke" required/>我已知晓：退出后该设备上的会话将立即失效</label>`, submit: "确认退出" };
  if (modal.kind === "session-revoke-others-confirm") return { title: "踢出其他设备", fields: `<div class="notice">踢出后除当前会话外的全部会话立即失效，其他设备需重新登录；当前会话不受影响。</div>` + fieldsInfo([["其他会话", `${item.other_count ?? "—"} 个`]]) + `<label class="check-item"><input type="checkbox" name="confirm_revoke" required/>我已知晓：除当前会话外的全部会话将立即失效</label>`, submit: "确认踢出" };
  if (modal.kind === "storage-reconcile-confirm") {
    // 清理批大小可选（stage 29-4，28-4 残留；32-4 改下拉 + 自定义输入）：
    // 默认每批 100 个，可改 50/200 预设或 1–1000 的任意数值；分批提示随
    // 所选批大小联动（events.js 的 [data-batch-limit] 与
    // [data-batch-limit-custom] 处理），孤儿数不超过所选批大小时提示隐藏；
    // 提示元素始终渲染（不适用时 hidden），否则改选更小批大小时无处可改。
    const batchLimit = item.batch_limit || 100;
    // 失败跳过（stage 31-3，28-4 残留）：上次清理有失败文件时，弹窗给出
    // 默认勾选的跳过选项，勾选后重复清理不再重试这些文件；取消勾选
    // 则再次尝试。失败清单见存储对账页“上次清理失败”分区。
    const skipFailed = (item.failed_keys || []).length
      ? `<label class="check-item"><input type="checkbox" name="skip_failed" checked/>跳过上次失败的 ${item.failed_keys.length} 个文件（不再重试）</label>` : "";
    return { title: "确认清理孤儿文件", fields: `<div class="notice">清理将永久删除下列孤儿文件，不可恢复；缺失记账只报告，不删除记账行。</div>` + fieldsInfo([["工作空间", e(item.workspace_name)], ["孤儿文件", `${item.orphan_count} 个`], ["占用空间", formatSize(item.orphan_size_bytes)], ["缺失记账", `${item.missing_count} 条（仅报告）`]]) + batchLimitField(batchLimit, item.orphan_count || 0) + `<div class="notice" data-batch-notice${item.orphan_count > batchLimit ? "" : " hidden"}>孤儿文件较多，本次最多清理前 ${batchLimit} 个，清理后可继续下一批。</div>` + skipFailed + `<label class="check-item"><input type="checkbox" name="confirm_reconcile" required/>我已知晓：清理后孤儿文件将永久删除，不可恢复</label>`, submit: "确认清理" };
  }
  if (modal.kind === "user-access") return { title: `${item.display_name}的有效权限`, readOnly: true, fields: `<div class="live-permissions">${item.access.actions.map(key => tag(ACTIONS.find(([action]) => action === key)?.[1] || key)).join("")}</div>` + fieldsInfo(QUOTAS.map(([key, label]) => [label, e(item.access.quota[key])])) };
  if (modal.kind === "group-members") return { title: `${item.name}的成员`, readOnly: true, wide: true, fields: table(["成员", "账号", "状态", "操作"], item.users.map(user => [user.display_name, user.account, raw(badge(user.active ? "启用" : "停用")), raw(btn("配置", "admin-edit-member-user", user.id))]), "暂无成员") };
  return null;
}

export async function saveAdministration(api, modal, form, ctx) {
  const item = modal.item || {}, base = `/workspaces/${modal.workspaceId}`;
  if (modal.kind === "settings-edit") return { data: await api.request("/admin/settings", { method: "PATCH", revision: ctx.data.settings.revision, body: { platform_name: form.get("platform_name"), invitations_enabled: form.has("invitations_enabled"), self_registration_enabled: form.has("self_registration_enabled"), default_group_id: form.get("default_group_id") || null, ...Object.fromEntries(["global_concurrent_jobs", "max_upload_mib", "max_samples"].map(key => [key, Number(form.get(key))])) } }) };
  if (["connection-new", "connection-edit"].includes(modal.kind)) {
    const body = { name: form.get("name"), endpoint: form.get("endpoint"), model: form.get("model"), capabilities: form.getAll("capabilities"), active: form.has("active") };
    if (form.get("secret")) body.secret = form.get("secret");
    await api.request(`/admin/model-connections${item.id ? `/${item.id}` : ""}`, { method: item.id ? "PATCH" : "POST", revision: item.revision, body }); return {};
  }
  if (modal.kind === "invite-new") {
    const result = (await api.request("/admin/invitations", { method: "POST", body: { workspace_id: form.get("workspace_id"), group_id: form.get("group_id") || null, role: form.get("role"), days: Number(form.get("days")) } })).data;
    ctx.generatedInvite = `${ctx.origin}/#/register?invitation=${encodeURIComponent(result.invitation)}`; return {};
  }
  if (["password-own", "password-reset"].includes(modal.kind)) {
    if (form.get("password") !== form.get("confirm")) throw new Error("两次输入的密码不一致");
    await api.request(modal.kind === "password-own" ? "/auth/password" : `/admin/users/${item.id}/password`, { method: "POST", body: { password: form.get("password"), current_password: form.get("current_password") || null } });
    return modal.kind === "password-own" || item.id === ctx.session.user.id ? { destination: "/login" } : {};
  }
  if (modal.kind === "profile") { await api.request("/auth/profile", { method: "PATCH", revision: ctx.session.user.revision, body: { display_name: form.get("display_name") } }); return {}; }
  if (modal.kind === "workspace-edit") { await api.request(base, { method: "PATCH", revision: ctx.workspace.revision, body: { name: form.get("name") } }); return {}; }
  if (modal.kind === "workspace-invite") {
    const max = String(form.get("max_uses") || "").trim();
    const res = (await api.request(`${base}/invites`, { method: "POST", body: { role: form.get("role"), days: Number(form.get("days")), max_uses: max ? Number(max) : null, require_approval: form.has("require_approval") } })).data;
    ctx.generatedSpaceInvite = { code: res.code, url: `${ctx.origin}/#/join?code=${encodeURIComponent(res.code)}` };
    return {};
  }
  if (modal.kind === "workspace-join") {
    const res = (await api.request("/workspaces/join", { method: "POST", body: { code: String(form.get("code") || "").trim() } })).data;
    if (res.status === "joined" || res.status === "already_member") { ctx.ui.workspaceId = res.workspace_id; }
    if (res.status === "pending") return { toast: "申请已提交，等待管理员审核" };
    if (res.status === "already_member") return { toast: "你已是该空间成员" };
    return {};
  }
  if (modal.kind === "workspace-delete") {
    await api.request(`${base}?confirm_name=${encodeURIComponent(form.get("confirm_name"))}`, { method: "DELETE", revision: ctx.workspace.revision });
    ctx.ui.workspaceId = "";
    return { destination: "/space" };
  }
  if (modal.kind === "member-remove") { await api.request(`${base}/members/${item.user_id}/remove`, { method: "POST" }); return {}; }
  if (modal.kind === "session-revoke-confirm") {
    if (!form.has("confirm_revoke")) throw new Error("请先勾选确认踢出会话");
    await api.request(`/admin/sessions/${item.id}`, { method: "DELETE" });
    return { toast: "已踢出该会话" };
  }
  if (modal.kind === "session-revoke-own-confirm") {
    if (!form.has("confirm_revoke")) throw new Error("请先勾选确认退出该设备");
    await api.request(`/auth/sessions/${item.id}`, { method: "DELETE" });
    return { toast: "已退出该会话" };
  }
  if (modal.kind === "session-revoke-others-confirm") {
    if (!form.has("confirm_revoke")) throw new Error("请先勾选确认踢出其他设备");
    const res = (await api.request("/auth/sessions/revoke-others", { method: "POST" })).data;
    return { toast: `已退出其他 ${res.revoked} 个会话` };
  }
  if (modal.kind === "storage-reconcile-confirm") {
    // 存储对账确认清理（stage 25-5，28-4 改分批清理，29-4 批大小可选，
    // 31-3 失败文件跳过与失败原因记录，32-4 批大小支持任意数值）：显式
    // dry_run=false 才删孤儿文件；limit 按弹窗所选批大小传（预设 50/100/200，
    // 或自定义 1–1000 的整数，缺省与非法值回落 100），后端上限仍为 1000；上次失败的文件默认跳过（勾选 skip_failed 时把
    // 其 storage_key 随 skip_keys 传回），取消勾选则再次尝试；清理结果
    // 存入 ctx.storageFailed 供对账页展示失败原因，提示里区分本次失败
    // 数、跳过数与剩余数。
    if (!form.has("confirm_reconcile")) throw new Error("请先勾选确认清理孤儿文件");
    const rawLimit = form.get("batch_limit");
    let batchLimit = 100;
    if (["50", "100", "200"].includes(String(rawLimit))) batchLimit = Number(rawLimit);
    else if (rawLimit === "custom") {
      const custom = String(form.get("batch_limit_custom") || "").trim();
      if (/^\d+$/.test(custom) && Number(custom) >= 1 && Number(custom) <= 1000) batchLimit = Number(custom);
    }
    const body = { dry_run: false, limit: batchLimit };
    const skipKeys = form.has("skip_failed") ? (item.failed_keys || []) : [];
    if (skipKeys.length) body.skip_keys = skipKeys;
    const res = (await api.request(`/admin/workspaces/${encodeURIComponent(item.workspace_id)}/storage/reconcile`, { method: "POST", body })).data;
    const failedCount = res.failed?.length || 0;
    const skippedCount = res.skipped_failed?.length || 0;
    const remaining = res.remaining_orphan_count || 0;
    ctx.storageFailed = { workspace_id: item.workspace_id, failed: res.failed || [], skipped_failed: res.skipped_failed || [], deleted_count: res.deleted_count, remaining_orphan_count: remaining };
    let message = `已清理 ${res.deleted_count} 个孤儿文件`;
    if (failedCount) message += `，${failedCount} 个失败（原因见下方）`;
    if (skippedCount) message += `，跳过 ${skippedCount} 个上次失败文件`;
    if (remaining > 0) message += `，还剩 ${remaining} 个`;
    return { toast: message };
  }
  return null;
}

export async function administrationAction(action, id, { api, ctx, openModal, render, load, toast }) {
  if (!action.startsWith("admin-")) return false;
  const user = ctx.data.data?.find(item => item.id === id);
  if (action === "admin-test-connection") {
    if (ctx.adminBusy) return true;
    ctx.adminBusy = true;
    try { toast("正在测试模型连接…"); const result = (await api.request(`/admin/model-connections/${id}/test`, { method: "POST" })).data; await load(); toast(result.health.message); }
    finally { ctx.adminBusy = false; }
  }
  if (action === "admin-edit-connection") openModal("connection-edit", ctx.data.connections.find(item => item.id === id));
  if (action === "admin-reset-password") openModal("password-reset", user);
  if (action === "admin-issue-reset-code") {
    const result = (await api.request("/auth/password-reset-codes", { method: "POST", body: { account: user.account } })).data;
    ctx.generatedResetCode = { account: result.account, code: result.code, expires_at: result.expires_at };
    toast(`已为 ${user.account} 生成重置码，15 分钟内有效`); render();
  }
  if (action === "admin-copy-reset-code") { await navigator.clipboard.writeText(ctx.generatedResetCode?.code || ""); toast("重置码已复制"); }
  if (action === "admin-hide-reset-code") { ctx.generatedResetCode = null; render(); }
  if (action === "admin-user-access") openModal("user-access", { ...user, access: (await api.request(`/admin/users/${id}/access`)).data });
  if (action === "admin-group-members") openModal("group-members", { ...user, users: await api.all(`/admin/users?group_id=${id}`) });
  if (action === "admin-edit-member-user") openModal("user-edit", ctx.ui.modal.item.users.find(item => item.id === id));
  if (action === "admin-remove-member") openModal("member-remove", ctx.data.members.data.find(item => item.user_id === id));
  if (action === "admin-copy-invite") { await navigator.clipboard.writeText(ctx.generatedInvite); toast("邀请链接已复制"); }
  if (action === "admin-hide-invite") { ctx.generatedInvite = null; render(); }
  if (action === "admin-copy-space-invite") { await navigator.clipboard.writeText(ctx.generatedSpaceInvite?.url || ""); toast("空间邀请链接已复制"); }
  if (action === "admin-hide-space-invite") { ctx.generatedSpaceInvite = null; render(); }
  if (action === "admin-revoke-space-invite") { await api.request(`/workspaces/${ctx.workspace.id}/invites/${id}/revoke`, { method: "POST" }); toast("已撤销空间邀请"); await load(); }
  if (action === "admin-revoke-invitation") { await api.request(`/admin/invitations/${id}/revoke`, { method: "POST" }); toast("已撤销注册邀请"); await load(); }
  // 管理端“踢出”先弹二次确认（stage 25-2）：此前 events.js 的单动作路由
  // 被 administrationAction 截获而从未执行，按钮点下无反应，见本轮修复。
  if (action === "admin-revoke-session") openModal("session-revoke-confirm", user);
  // 存储对账“确认清理”先弹二次确认（stage 25-5）：弹窗里带上预览结果
  // （孤儿数/占用空间/缺失记账），确认后才调 dry_run=false 清理。
  if (action === "admin-reconcile-storage") {
    const result = ctx.storageReconcile || {};
    const space = (ctx.workspaces || []).find(item => item.id === id) || ctx.workspace || {};
    // 失败跳过（stage 31-3）：把上次清理失败的文件 key 带进弹窗，默认勾选跳过；
    // 只认同一空间的上次结果，换空间后不沿用。
    const failed = ctx.storageFailed?.workspace_id === id ? (ctx.storageFailed.failed || []) : [];
    openModal("storage-reconcile-confirm", { workspace_id: id, workspace_name: space.name || id, orphan_count: result.orphan_count || 0, orphan_size_bytes: result.orphan_size_bytes || 0, missing_count: result.missing_count || 0, batch_limit: 100, failed_keys: failed.map(item => item.storage_key) });
  }
  if (action === "admin-approve-join" || action === "admin-reject-join") {
    await api.request(`/workspaces/${ctx.workspace.id}/join-requests/${id}/review`, { method: "POST", body: { decision: action === "admin-approve-join" ? "approve" : "reject" } });
    toast(action === "admin-approve-join" ? "已批准加入" : "已拒绝申请");
    await load();
  }
  return true;
}
