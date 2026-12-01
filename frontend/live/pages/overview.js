import { ACTIONS, badge, btn, can, date, dsPageHeader, e, fieldsInfo, graceDaysFilter, jobDuration, link, options, pageHeader, pager, progressBar, QUOTAS, raw, stallChip, table, tag, TASKS, workspaceRequired } from "../components.js?v=stage57-10";

const JOB_STATUS_LABELS = { draft: "草稿", queued: "排队中", preparing: "准备中", running: "运行中", stopping: "停止中", succeeded: "已完成", failed: "失败", stopped: "已停止", cancelled: "已取消" };

// 58-2 总览页仪表盘式布局：主指标 hero 带 + 主栏/侧栏两栏，取代 56-2 的
// 通栏卡片流（统计卡片行 + 节点健康/最近训练/快捷入口/近期操作四张卡片）。
// 指标区主次分层：首项大数字（40px）为主指标，其余为次指标、竖线分隔；
// 内容分区不再通栏：主栏是最近训练状态点列表（无框），侧栏是节点健康 /
// 快捷入口 / 近期操作三张卡片；节点健康与最近训练版式各异、视觉区分。
// 数据口径与 56-2 一致（counts.jobs/failed、nodes 摘要、recent_jobs、
// activity、pending_items），只改版式，不改后端接口。

// 指标 hero：首项为主指标大数字，其余为次指标；训练中与失败大于 0 时
// 仍以 is-active 高亮（22-2 口径）；无权限的计数为 null 时该项不出现。
function dashHero(values, nodes) {
  const metrics = [["训练作业", values.jobs ?? null, "/runs", false],
    ["在线节点", nodes ? `${nodes.nodes?.online ?? 0} / ${nodes.nodes?.total ?? 0}` : null, "/monitor", false],
    ["训练中", values.active ?? null, "/runs?status=running", true],
    ["失败", values.failed ?? null, "/runs?status=failed", true]].filter(([, value]) => value !== null);
  if (!metrics.length) return "";
  const [first, ...rest] = metrics;
  const linkHtml = ([label, value, href, highlight], primary) =>
    `<a href="#${e(href)}" class="${primary ? "ds-dash-hero-main" : "ds-dash-hero-item"}${highlight && Number(value) > 0 ? " is-active" : ""}"><strong>${e(String(value))}</strong><span>${e(label)}</span></a>`;
  return `<section class="ds-dash-hero">${linkHtml(first, true)}${rest.length ? `<div class="ds-dash-hero-rest">${rest.map(item => linkHtml(item, false)).join("")}</div>` : ""}</section>`;
}

// 待处理事项：细长提示条（不再走 statStrip 卡片行），标签 +  inline 链接。
function dashPending(pItems) {
  if (!pItems.length) return "";
  return `<div class="ds-dash-pending"><span class="ds-dash-pending-label">待处理事项</span>` +
    pItems.map(item => `<a href="#${e(item.href)}">${e(item.label)} <strong>${item.count}</strong></a>`).join("") + `</div>`;
}

// 节点健康（侧栏）：聚合计数改走紧凑行（标签 + 数值 + 占用比进度条），
// 不再是 56-2 的横向摘要 dl；无节点时只给空态。progressBar 走 23-1 的
// data-progress + applyProgressWidths 口径，不写行内样式。
function nodeHealthRows(nodes) {
  const summary = nodes.nodes || { total: 0, online: 0 };
  const cpu = nodes.cpu || { total: 0, occupied: 0 };
  const cuda = nodes.cuda || { total: 0, occupied: 0 };
  if (!summary.total) return '<div class="empty-state">暂无计算节点</div>';
  const pct = (a, b) => (b ? Math.round(((a ?? 0) / b) * 100) : 0);
  const row = (label, occupied, total) =>
    `<div class="ds-dash-node-row"><div class="ds-dash-node-line"><span>${e(label)}</span><strong>${occupied ?? 0} / ${total ?? 0}</strong></div>${progressBar(pct(occupied, total))}</div>`;
  return row("在线节点", summary.online, summary.total) + row("CPU 设备", cpu.occupied, cpu.total) + row("GPU 设备", cuda.occupied, cuda.total);
}

// 最近训练行状态点：运行中主色、已完成绿色、失败红色，其余灰色（克制配色，
// 复用基座 --accent/--green/--red，不引新色）。
const JOB_DOT_CLASS = { running: "is-running", preparing: "is-running", stopping: "is-running", succeeded: "is-ok", failed: "is-bad" };

function recentJobRow(item) {
  const accuracy = item.result?.accuracy == null ? "—" : `${(item.result.accuracy * 100).toFixed(1)}%`;
  // mock 徽标紧跟名称链接之后（47-1/47-4 口径：is_mock || result.mock，
  // 失败 mock 作业的 result 恒为空，靠 is_mock 也能打上徽标）。
  return `<li class="ds-dash-job ${JOB_DOT_CLASS[item.status] || "is-idle"}"><span class="ds-dash-job-dot" aria-hidden="true"></span>` +
    `<div class="ds-dash-job-body"><div class="ds-dash-job-title">${link(item.name, `/runs/${item.id}`)}${item.is_mock || item.result?.mock ? badge("演示数据") : ""}</div>` +
    `<div class="ds-dash-job-meta">${e(TASKS[item.task_type] || "—")} · ${e(item.model_name || "—")} · ${e(item.dataset_name || "—")} · ${jobDuration(item)} · ${date(item.created_at)}</div></div>` +
    `<div class="ds-dash-job-side"><strong>${accuracy}</strong><span>${e(JOB_STATUS_LABELS[item.status] || item.status)}</span>${stallChip(item)}</div></li>`;
}

export function renderHome(ctx) {
  if (!ctx.workspace) return pageHeader("工作台") + workspaceRequired(ctx);
  const values = ctx.data.counts || {};
  const nodes = ctx.data.nodes || null;
  const actions = can(ctx, "training.write") ? '<a class="btn btn-primary" href="#/train/new">新建训练</a>' : "";
  const pItems = Array.isArray(ctx.data.pending_items) ? ctx.data.pending_items : [];
  // 最近训练：状态点列表（不再是 56-2 的八列表格），行内含任务类型 / 模型 /
  // 数据集 / 耗时 / 创建时间，右侧为准确率 + 状态；空态文案不变。
  const jobs = ctx.data.recent_jobs || [];
  const recentJobs = jobs.length
    ? `<ul class="ds-dash-jobs">${jobs.map(recentJobRow).join("")}</ul>`
    : '<div class="empty-state">暂无训练任务</div>';
  const shortcuts = [["新建训练", "/train/new", "training.write"], ["导入数据集", "/datasets/new", "datasets.write"], ["在线标注", "/annotation", "datasets.write"], ["模型仓库", "/models", "models.read"]].filter(([, , action]) => can(ctx, action)).map(([label, href]) => `<li><a href="#${href}">${e(label)}<span aria-hidden="true">›</span></a></li>`).join("");
  const actionNames = { "presets.create": "添加示例资产", "jobs.create": "创建任务", "jobs.submit": "提交任务", "jobs.stop": "停止任务", "projects.create": "新建项目", "datasets.create": "新增数据集", "dataset_versions.create": "导入数据", "models.create": "登记模型", "model_versions.create": "登记模型版本" };
  const activity = (ctx.data.activity || []).map(item => `<li><span class="ds-dash-timeline-dot" aria-hidden="true"></span><div><strong>${e(actionNames[item.action] || item.action)}</strong><span>${e(item.actor_name)}</span><time>${date(item.created_at)}</time></div></li>`).join("");
  const examplesBtn = can(ctx, "models.write") && can(ctx, "datasets.write") ? btn("添加示例资产", "modal", "examples") : "";
  // 58-2：hero 带 + 待处理细条 + 主栏/侧栏两栏网格；侧栏三张卡片（节点健康 /
  // 快捷入口 / 近期操作），主栏最近训练无框列表；侧边栏与页头不动。
  const railSection = (title, inner, action = "") =>
    `<section class="card ds-dash-rail-section"><div class="ds-dash-section-head"><h2>${e(title)}</h2>${action}</div>${inner}</section>`;
  return dsPageHeader("工作台", ctx.workspace?.name || "", actions) + dashHero(values, nodes) + dashPending(pItems) +
    `<div class="ds-dash-grid"><div class="ds-dash-main"><section class="ds-dash-recent"><div class="ds-dash-section-head"><h2>最近训练</h2>${can(ctx, "training.read") ? '<a class="entity-link" href="#/runs">全部训练</a>' : ""}</div>${recentJobs}</section></div>` +
    `<aside class="ds-dash-rail">` +
    (nodes ? railSection("节点健康", nodeHealthRows(nodes), '<a class="entity-link" href="#/monitor">资源监控</a>') : "") +
    railSection("快捷入口", `<ul class="ds-dash-links">${shortcuts || '<li><a href="#/space">用户空间<span aria-hidden="true">›</span></a></li>'}</ul>`, examplesBtn) +
    railSection("近期操作", activity ? `<ul class="ds-dash-timeline">${activity}</ul>` : '<div class="empty-state">暂无操作记录</div>') +
    `</aside></div>`;
}

export function renderSpace(ctx) {
  const create = ctx.session.access.actions.includes("workspaces.create") ? btn("创建空间", "modal", "workspace-new", "primary") : "";
  const joinBtn = btn("加入空间", "modal", "workspace-join");
  const spaces = `<div class="live-spaces">${ctx.workspaces.map(space => `<button class="live-space ${space.id === ctx.workspace?.id ? "selected" : ""}" data-action="select-workspace" data-id="${e(space.id)}"><strong>${e(space.name)}</strong>${space.id === ctx.workspace?.id ? tag("当前空间") : ""}</button>`).join("")}</div>`;
  if (!ctx.workspace) return pageHeader("用户空间", "", joinBtn + create) + spaces + workspaceRequired(ctx);
  const members = ctx.data.members;
  const inviteBanner = ctx.generatedSpaceInvite ? `<div class="notice"><label for="space-invite-url">空间邀请链接（仅显示本次）</label><div class="heading-actions"><input id="space-invite-url" class="input" readonly value="${e(ctx.generatedSpaceInvite.url)}"/>${btn("复制链接", "admin-copy-space-invite")}${btn("关闭", "admin-hide-space-invite")}</div></div>` : "";
  const inviteStatusLabels = { active: "有效", expired_grace: "已过期（宽限期内）", expired: "已过期（待清理）", exhausted: "已用完", revoked: "已撤销" };
  const inviteRows = (ctx.data.invites || []).map(inv => {
    const status = inv.status || (inv.revoked_at ? "revoked" : "active");
    return [
      inv.code_preview, raw(tag(inv.role === "viewer" ? "查看者" : "编辑者")), raw(tag(inv.require_approval ? "需审核" : "免审核")),
      inv.max_uses == null ? `${inv.used_count} / 不限` : `${inv.used_count} / ${inv.max_uses}`,
      date(inv.expires_at), raw(badge(inviteStatusLabels[status] || "有效")),
      status === "active" ? raw(btn("撤销", "admin-revoke-space-invite", inv.id)) : "—",
    ];
  });
  const requestRows = (ctx.data.joinRequests || []).map(req => [
    req.display_name, req.account, raw(tag(req.requested_role === "viewer" ? "查看者" : "编辑者")),
    raw(badge(({ pending: "待审批", approved: "已通过", rejected: "已拒绝" })[req.status] || req.status)),
    req.status === "pending" ? raw(`<div class="live-row-actions">${btn("批准", "admin-approve-join", req.id, "primary")}${btn("拒绝", "admin-reject-join", req.id)}</div>`) : date(req.reviewed_at),
  ]);
  const roleLabels = { admin: "空间管理员", editor: "研发成员", annotator: "标注员", viewer: "查看者" };
  const canTransfer = Boolean(ctx.session?.user?.is_admin || (ctx.session?.user?.id && ctx.workspace.owner_id === ctx.session.user.id));
  const formatQuota = q => {
    if (!q || !Object.keys(q).length) return "跟随平台";
    return QUOTAS.filter(([k]) => q[k] != null).map(([k, label]) => `${label}:${q[k]}`).join(" / ") || "跟随平台";
  };
  const gov = ctx.data.governanceSummary;
  const govSection = gov ? `<div class="section-heading"><h2>空间预算与成员账单</h2>${ctx.session?.user?.is_admin ? btn("配置空间预算", "gov-workspace-budget", ctx.workspace.id) : ""}</div>` +
    `<section class="live-stat-strip">${[["并发预算", `${gov.budget.usage.concurrent_jobs} / ${gov.budget.concurrent_jobs ?? "不限"}`], ["GPU 预算", `${gov.budget.usage.gpu_count} / ${gov.budget.gpu_count ?? "不限"}`], ["存储预算", `${(gov.budget.usage.storage_bytes / 1048576).toFixed(2)} MiB / ${gov.budget.storage_gib == null ? "不限" : `${gov.budget.storage_gib} GiB`}`]].map(([label, value]) => `<div><span>${label}</span><strong>${e(value)}</strong></div>`).join("")}</section>` +
    table(["成员", "角色", "空间子配额", "存储占用", "作业(总/运行/成功)", "GPU 时长", "智能 Token"], (gov.members || []).map(m => [
      raw(`<span class="live-source" title="${e(m.display_name)} (${e(m.account)})">${e(m.display_name)} (${e(m.account)})</span>`), raw(tag(roleLabels[m.role] || m.role)), formatQuota(m.quota),
      `${(m.storage_bytes / 1048576).toFixed(2)} MiB`,
      `${m.jobs.total} / ${m.jobs.active} / ${m.jobs.succeeded}`,
      `${(m.gpu_seconds / 3600).toFixed(2)} 小时`, String(m.assistant_tokens),
    ]), "暂无成员账单") : "";
  // 邀请列表宽限期展示与清理口径对齐（stage 28-2，27-3 残留）：选择宽限期后
  // 写 URL 的 grace_days，加载时透传到列表请求；30-2 起三档预设之外可
  // 自定义天数（0–365），由 graceDaysFilter 渲染下拉 + 自定义输入框。
  // 29-1：回显以后端接口返回的 grace_days 为准（ctx.invitesGraceDays），
  // 与 URL 不一致时以接口返回为准，未返回时回落到 URL 参数。
  const graceFilter = graceDaysFilter(ctx.invitesGraceDays, ctx.params?.get("grace_days") || "");
  const memberSection = can(ctx, "members.manage") ? `<div class="section-heading"><h2>空间成员</h2><div class="heading-actions">${btn("生成空间邀请", "modal", "workspace-invite")}${btn("添加成员", "modal", "member", "primary")}</div></div>` + inviteBanner +
    table(["成员", "账号", "空间角色", "空间子配额", "操作"], (members?.data || []).map(member => [member.display_name, member.account, raw(tag(roleLabels[member.role] || member.role)), formatQuota(member.quota),
      ctx.workspace.owner_id === member.user_id ? raw(tag("所有者")) : raw(`<div class="live-row-actions">${btn("配置成员", "edit-member", member.user_id)}${canTransfer ? btn("转让所有权", "transfer-owner", member.user_id) : ""}${btn("移除", "admin-remove-member", member.user_id)}</div>`) ]), "暂无空间成员") + pager(members?.pagination) +
    govSection +
    `<div class="section-heading"><h2>空间邀请码</h2>${graceFilter}</div>` + table(["邀请码", "默认角色", "加入方式", "使用次数", "过期时间", "状态", "操作"], inviteRows, "暂无空间邀请") +
    `<div class="section-heading"><h2>加入申请</h2></div>` + table(["姓名", "账号", "申请角色", "状态", "处理"], requestRows, "暂无加入申请") : "";
  return pageHeader("用户空间", "", (can(ctx, "assistants.use") ? `<a class="btn btn-secondary" href="#/assistants">智能辅助</a>` : "") + (can(ctx, "members.manage") && can(ctx, "assistants.use") ? btn("智能辅助授权", "assistant-policy") : "") + btn("个人资料", "modal", "profile") + btn("修改密码", "modal", "password-own") + joinBtn + create + (can(ctx, "members.manage") ? btn("修改空间", "modal", "workspace-edit") + btn("删除空间", "modal", "workspace-delete") : "")) + spaces +
    `<div class="section-heading"><h2>我的权限</h2></div><div class="permission-grid live-permissions">${ACTIONS.filter(([key]) => ctx.access.actions.includes(key)).map(([, label]) => tag(label)).join("") || tag("暂无权限")}</div>` +
    `<div class="section-heading"><h2>资源上限</h2></div>` + fieldsInfo(QUOTAS.map(([key, label]) => [label, e(ctx.access.quota[key] ?? 0)])) +
    (ctx.data.storage ? `<div class="section-heading"><h2>文件存储</h2></div>` + fieldsInfo([
      ['我的文件', `${(ctx.data.storage.personal_bytes / 1048576).toFixed(2)} MiB`],
      ['当前空间', `${(ctx.data.storage.workspace_bytes / 1048576).toFixed(2)} MiB`],
      ['数据版本', `${((ctx.data.storage.categories.dataset || 0) / 1048576).toFixed(2)} MiB`],
      ['模型产物', `${((ctx.data.storage.categories.artifact || 0) / 1048576).toFixed(2)} MiB`],
      ['处理候选', `${((ctx.data.storage.categories.candidate || 0) / 1048576).toFixed(2)} MiB`],
      ['未归属文件', `${(ctx.data.storage.unattributed_bytes / 1048576).toFixed(2)} MiB`]]) : '') +
    (ctx.data.myJobs ? `<div class="section-heading"><h2>我的近期任务</h2></div>` + table(["任务", "类型", "状态", "创建时间"], (ctx.data.myJobs || []).map(job => [
      raw(link(job.name, `/runs/${job.id}`)), raw(tag(TASKS[job.task_type] || job.job_kind || "—")), raw(badge(JOB_STATUS_LABELS[job.status] || job.status)), date(job.created_at),
    ]), "暂无个人任务") : "") +
    (ctx.data.sessions ? `<div class="section-heading"><h2>登录会话管理</h2>${ctx.data.sessions.length > 1 ? btn("踢出其他设备", "session-revoke-others") : ""}</div>` + table(["会话标识", "登录时间", "最后活跃", "客户端", "过期时间", "状态", "操作"], ctx.data.sessions.map(s => [
      raw(`<code>${e(s.id)}</code>`), date(s.created_at), date(s.last_active_at),
      raw(s.client_ip || s.client_agent ? `<div>${e(s.client_ip || "—")}</div>${s.client_agent ? `<span class="secondary live-source" title="${e(s.client_agent)}">${e(s.client_agent)}</span>` : ""}` : "—"),
      date(s.expires_at), raw(badge(s.current ? "当前设备" : "其他设备")),
      s.current ? raw(tag("当前会话")) : raw(btn("退出该设备", "session-revoke", s.id)),
    ]), "暂无活跃会话") : "") + memberSection;
}

const pending = {
  "/monitor": ["资源监控", "资源接入待完成"], "/annotation": ["在线标注", "智能标注待接入"], "/augmentation": ["数据增强", "数据处理待接入"],
  "/projects": ["训练项目", "训练执行待接入"], "/runs": ["训练任务", "训练执行待接入"], "/evaluation": ["模型评估", "评估执行待接入"],
  "/services": ["在线服务", "推理服务待接入"], "/api-keys": ["API KEY管理", "推理鉴权待接入"], "/admin/resources": ["资源管理", "Worker 待接入"],
  "/admin/jobs": ["作业管理", "调度待接入"], "/admin/settings": ["系统设置", "模型网关待接入"],
};
export function renderPending(path) {
  const [title, state] = pending[path] || ["页面不存在", "返回工作台"];
  return pageHeader(title) + `<div class="live-pending">${tag(state)}<div class="heading-actions"><a class="btn btn-secondary" href="#/datasets">数据集</a><a class="btn btn-secondary" href="#/models">模型仓库</a></div></div>`;
}
