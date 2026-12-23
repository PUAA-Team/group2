import { ACTIONS, DATASET_TASKS, badge, btn, can, card, date, e, fieldsInfo, input, link, options, pageHeader, pager, QUOTAS, raw, ROLE_LABELS, select, table, tag, TASKS, toolbar } from "./components.js?v=stage22a-sample-scroll-2";
import { actionLabel } from "./labels.js?v=stage22a-sample-scroll-2";
import { extraJobView, jobTabs, renderExtraJobs } from './admin-workflows.js?v=stage22a-sample-scroll-2';
import { filterControls, auditExport } from './query-controls.js?v=stage22a-sample-scroll-2';
import { cssVar } from './preferences.js?v=stage22a-sample-scroll-2';

const catalogs = { "/admin/data": "datasets", "/admin/models": "models", "/admin/jobs": "jobs", "/admin/audit": "audit" };
const titles = { datasets: "数据管理", models: "模型管理", jobs: "作业管理", audit: "操作记录" };
const kinds = { train: "训练", evaluate: "评估", service: "在线服务" };
const states = { draft: "草稿", queued: "排队中", preparing: "准备中", running: "运行中", ready: "已就绪", stopping: "停止中", stopped: "已停止", cancelled: "已取消", succeeded: "已完成", failed: "失败" };
const capabilities = { text: "文本", vision: "视觉", json: "结构化输出" };
export const isManagementPage = path => !!catalogs[path] || ["/admin/stats", "/admin/settings"].includes(path);
const spaceFilter = ctx => `<select class="select filter-select" data-query-filter="space" aria-label="工作空间筛选">${options([["", "全部工作空间"], ...ctx.workspaces.map(item => [item.id, item.name])], ctx.params?.get("space") || "")}</select>`;

export async function loadManagement(api, ctx, signal) {
  const query = new URLSearchParams({ page: ctx.page || 1, page_size: 20, q: ctx.q || "" });
  for (const key of ["space", "status", "job_kind", 'task_type', 'creator', 'created_from', 'created_to', 'action']) if (ctx.params.get(key)) query.set(key, ctx.params.get(key));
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
  return api.request(`/admin/asset-catalog/${catalogs[ctx.path]}?${query}`, { signal });
}

function trendChart(rows) {
  const values = rows.map(row => row.train + row.evaluate + row.service), max = Math.max(1, ...values);
  return `<div class="console-trend"><svg width="100%" height="210" role="img" aria-label="最近14天作业创建数量">${[...new Set([0, Math.ceil(max / 2), max])].map(value => `<line x1="36" y1="${170 - value / max * 130}" x2="96%" y2="${170 - value / max * 130}" stroke="${cssVar('--chart-grid', '#e3e5e8')}"/><text x="28" y="${175 - value / max * 130}" text-anchor="end">${value}</text>`).join("")}${values.map((value, i) => `<rect x="${12 + i * 6}%" y="${170 - value / max * 130}" width="3%" height="${value / max * 130}" rx="2" fill="${cssVar('--chart-bar', '#51768d')}"><title>${e(rows[i].date)}：${value}</title></rect>`).join("")}<text x="12%" y="199">${e(rows[0]?.date || "")}</text><text x="96%" y="199" text-anchor="end">${e(rows.at(-1)?.date || "")}</text></svg></div>`;
}

function resourcePanel(data) {
  const r = data.resources;
  if (!r) return '';
  const stages = { artifact_upload: '产物上传', input_transfer: '输入传输', model_loading: '模型加载', preparing: '准备', training: '训练', evaluation: '评估', inference: '推理', unreported: '未报告阶段' };
  return '<div class="section-heading"><h2>文件与执行</h2></div>' + fieldsInfo([
    ['文件存储', r.storage_bytes == null ? '—' : `${(r.storage_bytes / 1048576).toFixed(2)} MiB`],
    ['GPU 预留时长', r.gpu_reserved_seconds == null ? '—' : `${(r.gpu_reserved_seconds / 3600).toFixed(3)} 小时`],
    ['GPU 运行中预留', r.gpu_active_seconds == null ? '—' : `${(r.gpu_active_seconds / 3600).toFixed(3)} 小时`],
    ['CPU 预留时长', r.cpu_reserved_seconds == null ? '—' : `${(r.cpu_reserved_seconds / 3600).toFixed(3)} 小时`],
    ['已确认智能请求', e(r.confirmed_assistant_requests ?? '—')], ['已报告 Token', e(r.reported_assistant_tokens ?? '—')]]) +
    (Object.keys(data.failure_stages || {}).length ? '<div class="section-heading"><h2>失败阶段</h2></div>' + fieldsInfo(Object.entries(data.failure_stages).map(([key, count]) => [stages[key] || key, e(count)])) : '');
}

export function renderManagement(ctx) {
  if (extraJobView(ctx)) return renderExtraJobs(ctx, spaceFilter(ctx));
  if (ctx.path === "/admin/settings") return renderSettings(ctx);
  if (ctx.path === "/admin/stats") {
    const data = ctx.data, counts = data.counts || {};
    return pageHeader("统计面板", "", btn("刷新", "refresh")) + `<div class="toolbar">${spaceFilter(ctx)}${filterControls(ctx)}</div><section class="console-summary console-summary-six">${[["用户", "users"], ["数据集", "datasets"], ["模型", "models"], ["全部作业", "jobs"], ["运行中", "active"], ["失败作业", "failed"]].filter(([, key]) => counts[key] !== null).map(([label, key]) => `<div><span>${label}</span><strong>${counts[key] ?? "—"}</strong></div>`).join("")}</section><div class="console-detail-grid">${card(`<div class="card-header"><h2>作业趋势</h2></div>${trendChart(data.trend || [])}`)}${card(`<div class="card-header"><h2>作业状态</h2></div>${fieldsInfo(Object.entries(data.states || {}).map(([state, count]) => [states[state] || state, e(count)]))}`)}</div>${resourcePanel(data)}<div class="section-heading"><h2>工作空间</h2></div>${table(["工作空间", "作业数"], (data.workspaces || []).map(item => [item.name, item.jobs]))}`;
  }
  const kind = catalogs[ctx.path], data = ctx.data.data || [];
  const jobFilters = kind === "jobs" ? `<select class="select filter-select" data-query-filter="job_kind" aria-label="作业类型">${options([["", "全部类型"], ...Object.entries(kinds)], ctx.params.get("job_kind") || "")}</select><select class="select filter-select" data-query-filter="status" aria-label="作业状态">${options([["", "全部状态"], ...Object.entries(states)], ctx.params.get("status") || "")}</select>` : ['datasets', 'models'].includes(kind) ? `<select class="select filter-select" data-query-filter="status" aria-label="归档状态">${options([['', '全部资产'], ['active', '未归档'], ['archived', '已归档']], ctx.params.get('status') || '')}</select>` : kind === 'audit' ? `<select class="select filter-select" data-query-filter="status" aria-label="操作结果">${options([['', '全部结果'], ['success', '成功'], ['failure', '失败']], ctx.params.get('status') || '')}</select>` : "";
  const heads = kind === "audit" ? ["时间", "操作", "操作者", "工作空间", "目标", "结果", '错误码', '请求编号'] : kind === "jobs" ? ["作业", "类型", "工作空间", "创建人", "状态", "资源", "创建时间", "操作"] : ["名称", "任务", "工作空间", "创建人", "最新版本", ...(kind === "datasets" ? ["样本数"] : ["训练器"]), '状态', '存储', "创建时间"];
  const rows = data.map(item => {
    if (kind === "audit") return [date(item.created_at), actionLabel(item.action), item.actor_name, item.workspace_name, raw(`<span class="live-source">${e(item.target_id)}</span>`), raw(badge(item.result === "success" ? "已保存" : "失败")), item.error_code || '—', raw(`<span class="live-source" title="${e(item.request_id || '')}">${e(item.request_id || '—')}</span>`)];
    const href = kind === "jobs" ? `/runs/${item.id}?workspace=${item.workspace_id}` : `/${kind}/${item.id}?workspace=${item.workspace_id}`;
    if (kind === "jobs") {
      const op = ["draft", "queued", "preparing", "running", "ready"].includes(item.status)
        ? btn(["draft", "queued"].includes(item.status) ? "取消" : "停止", "admin-job-stop", `${item.workspace_id}:${item.id}`)
        : ["succeeded", "failed", "stopped", "cancelled"].includes(item.status)
          ? btn("重跑", "admin-job-retry", `${item.workspace_id}:${item.id}`)
          : "—";
      return [raw(link(item.name, href)), raw(tag(kinds[item.kind])), item.workspace_name, item.actor_name, raw(badge(states[item.status] || item.status)), raw(tag(item.device_kind === "cuda" ? "GPU" : "CPU")), date(item.created_at), raw(`<div class="live-row-actions">${op}</div>`)];
    }
    return [raw(link(item.name, href)), raw(tag(DATASET_TASKS[item.task_type])), item.workspace_name, item.actor_name, kind === "datasets" ? item.latest_version ? `v${item.latest_version.number}` : "—" : item.latest_version?.version || "—", kind === "datasets" ? item.latest_version?.sample_count ?? "—" : item.trainer_id, raw(badge(item.archived ? '已归档' : '正常')), `${((item.storage_bytes || 0) / 1024).toFixed(1)} KiB`, date(item.created_at)];
  });
  const types = ['datasets', 'models'].includes(kind) ? `<select class="select filter-select" data-query-filter="task_type" aria-label="任务类型">${options([['', '全部任务'], ...Object.entries(kind === "datasets" ? DATASET_TASKS : TASKS)], ctx.params.get('task_type') || '')}</select>` : '';
  return pageHeader(titles[kind], '', kind === 'audit' ? auditExport(ctx) : '') + (kind === 'jobs' ? jobTabs(ctx) : '') + toolbar(ctx.q, spaceFilter(ctx) + jobFilters + types + filterControls(ctx), kind === "audit" ? "搜索操作" : "搜索名称") + table(heads, rows) + pager(ctx.data.pagination);
}

const numberText = value => Number.isFinite(value) ? new Intl.NumberFormat("zh-CN").format(value) : "—";
const mib = value => new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 3 }).format(value) + " MiB";
const policyValue = (configured, effective, unit) => configured == null
  ? `${numberText(effective)} ${unit}（部署默认）`
  : `${numberText(configured)} ${unit}`;

function renderSettings(ctx) {
  const config = ctx.data.settings, effective = config.effective;
  const defaultGroup = ctx.groups?.find(g => g.id === config.default_group_id)?.name || (config.default_group_id || "未分组");
  return pageHeader("系统设置", "", btn("修改设置", "modal", "settings-edit", "primary")) +
    card(`<div class="card-header"><h2>平台设置</h2></div>${fieldsInfo([["平台名称", e(config.platform_name)], ["邀请注册", tag(config.invitations_enabled ? "开启" : "关闭")], ["开放注册", tag(config.self_registration_enabled ? "开启" : "关闭")], ["默认注册用户组", e(defaultGroup)], ["全局并发上限", e(config.global_concurrent_jobs)], ["平台排队上限", e(config.max_queued_jobs ?? 10000)], ["单用户每分钟提交上限", e(config.user_submit_limit_per_minute ?? 60)], ["推理预留并发", e(config.inference_reserved_jobs ?? 2)]])}`) +
    card(`<div class="card-header"><h2>数据导入与处理</h2></div>${fieldsInfo([
      ["单文件上限", e(mib(config.max_upload_mib))],
      ["单版本样本上限", e(numberText(config.max_samples))],
      ["实际生效：单文件", e(mib((effective?.max_upload_bytes ?? config.max_upload_mib * 1048576) / 1048576))],
      ["实际生效：样本数", e(numberText(effective?.max_samples ?? config.max_samples))],
      ["图像归档条目上限", e(numberText(effective?.archive_entry_ceiling ?? 10020))],
    ])}<p class="live-help">调高样本数不会放宽文件大小、图像归档及解压限制。降低上限不删除已有版本。</p>`) +
    card(`<div class="card-header"><h2>凭据有效期</h2></div>${fieldsInfo([
      ["密码重置码", e(policyValue(config.password_reset_code_minutes, effective?.password_reset_code_minutes ?? 15, "分钟"))],
      ["Worker 凭据", e(policyValue(config.worker_credential_days, effective?.worker_credential_days ?? 90, "天"))],
    ])}<p class="live-help">仅影响新签发或轮换；已发凭据不变。TLS、代理、数据库、安全密钥和节点心跳仍由部署配置管理。</p>`) +
    `<div class="section-heading"><h2>大模型连接</h2>${btn("新增连接", "modal", "connection-new", "primary")}</div>` +
    table(["连接", "服务地址", "模型", "能力", "凭据", "状态", "操作"], (ctx.data.connections || []).map(item => [item.name, raw(`<span class="live-source" title="${e(item.endpoint)}">${e(item.endpoint)}</span>`), item.model, raw(item.capabilities.map(capability => tag(capabilities[capability])).join(" ")), raw(tag(item.credential_set ? "已配置" : "未配置")), raw(badge(!item.active ? "停用" : item.health.status === "available" ? "连接成功" : item.health.status === "failed" ? "连接失败" : "未测试")), raw(`<div class="live-row-actions">${btn("配置", "admin-edit-connection", item.id)}${btn("测试连接", "admin-test-connection", item.id, "secondary", !item.active)}</div>`) ]));
}

export function administrationDialog(modal, ctx) {
  const item = modal.item || {};
  if (modal.kind === "settings-edit") {
    const config = ctx.data.settings, effective = config.effective;
    const ceiling = Math.max(config.max_samples, effective?.sample_ceiling ?? 50000);
    const uploadCeiling = Math.max(config.max_upload_mib, effective?.upload_ceiling_mib ?? 10);
    return { title: "平台设置", fields: input("平台名称", "platform_name", config.platform_name, 'required maxlength="40"') + `<div class="live-field-grid">${input("全局并发上限", "global_concurrent_jobs", config.global_concurrent_jobs, 'required type="number" min="1" max="100"')}${input("平台排队上限", "max_queued_jobs", config.max_queued_jobs ?? 10000, 'required type="number" min="1" max="1000000"')}${input("单用户每分钟提交上限", "user_submit_limit_per_minute", config.user_submit_limit_per_minute ?? 60, 'required type="number" min="1" max="10000"')}${input("推理预留并发", "inference_reserved_jobs", config.inference_reserved_jobs ?? 2, 'required type="number" min="0" max="100"')}</div><h3>数据导入与处理</h3><div class="live-field-grid">${input("单文件上限 / MiB", "max_upload_mib", config.max_upload_mib, `required type="number" min="1" max="${e(uploadCeiling)}"`)}${input("单版本样本上限", "max_samples", config.max_samples, `required type="number" min="2" max="${e(ceiling)}"`)}</div><p class="live-help">样本数可调至 ${e(numberText(effective?.sample_ceiling ?? 50000))} 条；与文件大小及归档条目上限独立。</p><h3>凭据有效期</h3><div class="live-field-grid">${input("密码重置码 / 分钟", "password_reset_code_minutes", config.password_reset_code_minutes ?? "", 'type="number" min="5" max="30" placeholder="部署默认"')}${input("Worker 凭据 / 天", "worker_credential_days", config.worker_credential_days ?? "", 'type="number" min="1" max="365" placeholder="部署默认"')}</div><p class="live-help">留空沿用部署默认；只影响此后签发或轮换。</p>` +
      select("开放注册默认用户组", "default_group_id", options([["", "未分组"], ...(ctx.groups || []).map(group => [group.id, group.name])], config.default_group_id || "")) +
      `<label class="check-item"><input type="checkbox" name="invitations_enabled" ${config.invitations_enabled ? "checked" : ""}/>允许邀请注册</label>` +
      `<label class="check-item"><input type="checkbox" name="self_registration_enabled" ${config.self_registration_enabled ? "checked" : ""}/>允许开放自由注册</label>` };
  }
  if (["connection-new", "connection-edit"].includes(modal.kind)) return { title: item.id ? "配置大模型连接" : "新增大模型连接", fields: input("连接名称", "name", item.name || "", 'required maxlength="100"') + input("API基础地址", "endpoint", item.endpoint || "", 'required type="url" maxlength="1000" placeholder="https://example.com/v1"') + input("模型名称", "model", item.model || "", 'required maxlength="200"') + input(item.id ? "更换API密钥" : "API密钥", "secret", "", `type="password" autocomplete="new-password" maxlength="512" ${item.id ? "" : "required"}`) + `<fieldset class="live-check-field"><legend>模型能力</legend><div class="live-checks">${Object.entries(capabilities).map(([key, label]) => `<label><input type="checkbox" name="capabilities" value="${key}" ${(item.capabilities || ["text"]).includes(key) ? "checked" : ""}/>${label}</label>`).join("")}</div></fieldset><label class="check-item"><input type="checkbox" name="active" ${item.active !== false ? "checked" : ""}/>启用连接</label>` + (item.health?.message ? `<div class="notice">${e(item.health.message)}</div>` : "") };
  if (modal.kind === "invite-new") return { title: "邀请成员注册", fields: select("工作空间", "workspace_id", options(ctx.workspaces.map(space => [space.id, space.name]), ctx.workspace?.id), "required") + select("用户组", "group_id", options([["", "未分组"], ...ctx.groups.map(group => [group.id, group.name])])) + select("空间角色", "role", options([["editor", ROLE_LABELS.editor], ["viewer", ROLE_LABELS.viewer]])) + input("有效天数", "days", 3, 'required type="number" min="1" max="7"'), submit: "生成邀请" };
  if (["password-own", "password-reset"].includes(modal.kind)) return { title: modal.kind === "password-own" ? "修改密码" : `重置密码：${item.display_name}`, fields: (modal.kind === "password-own" ? input("原密码", "current_password", "", 'required type="password" autocomplete="current-password"') : "") + input("新密码", "password", "", 'required type="password" minlength="12" maxlength="256" autocomplete="new-password"') + input("确认密码", "confirm", "", 'required type="password" minlength="12" maxlength="256" autocomplete="new-password"') };
  if (modal.kind === "profile") return { title: "个人资料", fields: fieldsInfo([["账号", e(ctx.session.user.account)]]) + input("姓名", "display_name", ctx.session.user.display_name, 'required maxlength="100"') };
  if (modal.kind === "workspace-edit") return { title: "修改空间名称", fields: input("空间名称", "name", ctx.workspace.name, 'required maxlength="100"') };
  if (modal.kind === "workspace-invite") return { title: "生成空间邀请", fields: select("空间角色", "role", options([["editor", ROLE_LABELS.editor], ["viewer", ROLE_LABELS.viewer]])) + input("有效天数", "days", 7, 'required type="number" min="1" max="30"') + input("最大使用次数（留空不限）", "max_uses", "", 'type="number" min="1" max="1000"') + `<label class="check-item"><input type="checkbox" name="require_approval"/>加入需要管理员/所有者审核</label>`, submit: "生成邀请" };
  if (modal.kind === "workspace-join") return { title: "通过邀请码加入空间", fields: input("空间邀请码", "code", item.code || "", 'required minlength="12" maxlength="200" autocomplete="off"'), submit: "加入" };
  if (modal.kind === "workspace-delete") return { title: "删除工作空间", fields: `<div class="notice">删除前需已清空空间内所有节点、任务、项目、模型和数据集。</div>` + input(`请输入「${ctx.workspace.name}」确认删除`, "confirm_name", "", 'required maxlength="100"'), submit: "确认删除" };
  if (modal.kind === "member-remove") return { title: "移除空间成员", fields: fieldsInfo([["成员", e(item.display_name)], ["账号", e(item.account)]]), submit: "确认移除" };
  if (modal.kind === "user-access") return { title: `${item.display_name}的有效权限`, readOnly: true, fields: `<div class="live-permissions">${item.access.actions.map(key => tag(ACTIONS.find(([action]) => action === key)?.[1] || key)).join("")}</div>` + fieldsInfo(QUOTAS.map(([key, label]) => [label, e(item.access.quota[key])])) };
  if (modal.kind === "group-members") return { title: `${item.name}的成员`, readOnly: true, wide: true, fields: table(["成员", "账号", "状态", "操作"], item.users.map(user => [user.display_name, user.account, raw(badge(user.active ? "启用" : "停用")), raw(btn("配置", "admin-edit-member-user", user.id))])) };
  return null;
}

export async function saveAdministration(api, modal, form, ctx) {
  const item = modal.item || {}, base = `/workspaces/${modal.workspaceId}`;
  if (modal.kind === "settings-edit") return { data: await api.request("/admin/settings", { method: "PATCH", revision: ctx.data.settings.revision, body: { platform_name: form.get("platform_name"), invitations_enabled: form.has("invitations_enabled"), self_registration_enabled: form.has("self_registration_enabled"), default_group_id: form.get("default_group_id") || null, ...Object.fromEntries(["global_concurrent_jobs", "max_queued_jobs", "user_submit_limit_per_minute", "inference_reserved_jobs", "max_upload_mib", "max_samples"].map(key => [key, Number(form.get(key))])), ...Object.fromEntries(["password_reset_code_minutes", "worker_credential_days"].filter(key => form.has(key)).map(key => [key, form.get(key) === "" ? null : Number(form.get(key))])) } }) };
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
    const message = res.status === "joined" ? `已加入「${res.workspace_name}」` : res.status === "already_member" ? `你已经是「${res.workspace_name}」的成员` : res.status === "pending" ? `已提交加入「${res.workspace_name}」的申请，等待管理员审批` : "已提交加入申请";
    return { message };
  }
  if (modal.kind === "workspace-delete") {
    await api.request(`${base}?confirm_name=${encodeURIComponent(form.get("confirm_name"))}`, { method: "DELETE", revision: ctx.workspace.revision });
    ctx.ui.workspaceId = "";
    return { destination: "/space" };
  }
  if (modal.kind === "member-remove") { await api.request(`${base}/members/${item.user_id}/remove`, { method: "POST" }); return {}; }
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
  if (action === "admin-approve-join" || action === "admin-reject-join") {
    await api.request(`/workspaces/${ctx.workspace.id}/join-requests/${id}/review`, { method: "POST", body: { decision: action === "admin-approve-join" ? "approve" : "reject" } });
    toast(action === "admin-approve-join" ? "已批准加入" : "已拒绝申请");
    await load();
  }
  return true;
}
