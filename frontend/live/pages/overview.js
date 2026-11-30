import { ACTIONS, badge, btn, can, card, date, dsPageHeader, e, fieldsInfo, graceDaysFilter, jobDuration, link, options, pageHeader, pager, QUOTAS, raw, sectionCard, statStrip, table, tag, TASKS, workspaceRequired } from "../components.js?v=stage58-1";

const JOB_STATUS_LABELS = { draft: "草稿", queued: "排队中", preparing: "准备中", running: "运行中", stopping: "停止中", succeeded: "已完成", failed: "失败", stopped: "已停止", cancelled: "已取消" };

// 节点健康摘要行（56-2，复用 /resources 同一 resource_summary 口径）：
// 在线节点在线/总数、CPU/GPU 设备总数与占用数；无节点时只给空态。
// 数值均为后端整数，缺字段时按 0 计，不输出 undefined/NaN。
function nodeHealth(nodes) {
  const summary = nodes.nodes || { total: 0, online: 0 };
  const cpu = nodes.cpu || { total: 0, occupied: 0 };
  const cuda = nodes.cuda || { total: 0, occupied: 0 };
  if (!summary.total) return '<div class="empty-state">暂无计算节点</div>';
  const device = d => `${d.total ?? 0} 个${(d.total ?? 0) ? `（占用 ${d.occupied ?? 0} 个）` : ""}`;
  return `<dl class="ds-node-health">` +
    `<div><dt>在线节点</dt><dd>${summary.online ?? 0} / ${summary.total ?? 0}</dd></div>` +
    `<div><dt>CPU 设备</dt><dd>${device(cpu)}</dd></div>` +
    `<div><dt>GPU 设备</dt><dd>${device(cuda)}</dd></div></dl>`;
}

export function renderHome(ctx) {
  if (!ctx.workspace) return pageHeader("工作台") + workspaceRequired(ctx);
  const values = ctx.data.counts || {};
  const nodes = ctx.data.nodes || null;
  // 56-2 总览页重做：统计卡片行改为四项健康信号——训练作业总数 / 在线节点 /
  // 训练中 / 失败；训练中与失败数量大于 0 时数值以主色强调（22-2 进行中高亮
  // 口径延伸到失败）。排队中 / 已完成 / 数据集不再占统计卡片，仍可从训练
  // 列表与资产目录到达；无权限的计数为 null 时该卡片直接不出现。
  const counts = [["训练作业", values.jobs ?? null, "/runs", false],
    ["在线节点", nodes?.nodes?.online ?? null, "/monitor", false],
    ["训练中", values.active ?? null, "/runs?status=running", true],
    ["失败", values.failed ?? null, "/runs?status=failed", true]].filter(([, value]) => value !== null);
  const actions = can(ctx, "training.write") ? '<a class="btn btn-primary" href="#/train/new">新建训练</a>' : "";
  // 最近训练表：mock 作业在名称链接之后打“演示数据”徽标（stage 47-1，
  // 与作业列表行同一文案、同一 tone；47-4 起判定走 job_summary.is_mock，
  // 46-1 的节点判定口径现已进列表行，result.mock 只作旧响应/无 is_mock
  // 字段时的回落；失败 mock 作业的 result 恒为空，靠 is_mock 也能打上徽标）。
  const rows = (ctx.data.recent_jobs || []).map(item => [raw(link(item.name, `/runs/${item.id}`) + (item.is_mock || item.result?.mock ? badge("演示数据") : "")), raw(tag(TASKS[item.task_type] || "—")), raw(badge(JOB_STATUS_LABELS[item.status] || item.status)), item.result?.accuracy == null ? "—" : `${(item.result.accuracy * 100).toFixed(1)}%`, item.model_name || "—", item.dataset_name || "—", jobDuration(item), date(item.created_at)]);
  const shortcuts = [["新建训练", "/train/new", "training.write"], ["导入数据集", "/datasets/new", "datasets.write"], ["在线标注", "/annotation", "datasets.write"], ["模型仓库", "/models", "models.read"]].filter(([, , action]) => can(ctx, action)).map(([label, href]) => `<a class="ds-quick-tile" href="#${href}">${e(label)}<span aria-hidden="true">›</span></a>`).join("");
  const actionNames = { "presets.create": "添加示例资产", "jobs.create": "创建任务", "jobs.submit": "提交任务", "jobs.stop": "停止任务", "projects.create": "新建项目", "datasets.create": "新增数据集", "dataset_versions.create": "导入数据", "models.create": "登记模型", "model_versions.create": "登记模型版本" };
  const activity = (ctx.data.activity || []).map(item => `<div class="console-activity"><strong>${e(actionNames[item.action] || item.action)}</strong><span>${e(item.actor_name)}</span><time>${date(item.created_at)}</time></div>`).join("");
  const pItems = Array.isArray(ctx.data.pending_items) ? ctx.data.pending_items : [];
  // 56-1 设计基座示范：页头与统计卡片行改走新共享组件 dsPageHeader/statStrip
  //（副标题为当前空间名；待处理事项同样走 statStrip，口径与 counts 一致）。
  // 56-2：最近训练、节点健康、快捷入口、近期操作全部改走 sectionCard；
  // 底部两栏（快捷入口 + 近期操作）走 .ds-home-bottom 网格，窄屏纵向堆叠。
  const pendingBar = pItems.length ? `<div class="section-heading"><h2>待处理事项</h2></div>` + statStrip(pItems.map(item => [item.label, item.count, item.href, false])) : "";
  const recentCard = sectionCard("最近训练",
    table(["任务", "任务类型", "状态", "准确率", "模型", "数据集", "耗时", "创建时间"], rows, "暂无训练任务"),
    can(ctx, "training.read") ? '<a class="entity-link" href="#/runs">全部训练</a>' : "", false);
  const nodeCard = nodes ? sectionCard("节点健康", nodeHealth(nodes), '<a class="entity-link" href="#/monitor">资源监控</a>') : "";
  const quickCard = sectionCard("快捷入口",
    `<div class="ds-quick-grid">${shortcuts || '<a class="ds-quick-tile" href="#/space">用户空间<span aria-hidden="true">›</span></a>'}</div>`,
    can(ctx, "models.write") && can(ctx, "datasets.write") ? btn("添加示例资产", "modal", "examples") : "");
  const activityCard = sectionCard("近期操作", activity || '<div class="empty-state">暂无操作记录</div>');
  return dsPageHeader("工作台", ctx.workspace?.name || "", actions) + statStrip(counts) + pendingBar + recentCard + nodeCard +
    `<div class="ds-home-bottom">${quickCard}${activityCard}</div>`;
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
