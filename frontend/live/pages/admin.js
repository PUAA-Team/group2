import { badge, btn, clientAgent, date, dsPageHeader, e, graceDaysFilter, icon, options, pageHeader, pager, sectionCard, tag, toolbar } from "../components.js?v=stage57-10";
import { formatSize } from "./assets.js?v=stage57-10";

// 58-4 管理端页大改：用户/用户组列表由五列/五列表格改为行列表（与 58-3
// 作业行列表同款：状态点 + 名称行 + 元数据行 + 右侧操作区），密集表格
// 清理；注册邀请区由六列表格改为同一行列表、进 sectionCard 卡片。
// 姓名与账号仍在同一行两行显示（22-3 口径），五个操作按钮、宽限期
// 选择器、邀请状态文案与撤销口径一律不变。
export function renderUsers(ctx) {
  const groups = ctx.tab === "groups";
  const items = ctx.data.data || [];
  const total = ctx.data.pagination?.total ?? items.length;
  const userRow = item => {
    const groupName = ctx.groups.find(g => g.id === item.group_id)?.name || (item.group_id ? "受限用户组" : "未分组");
    return `<li class="ds-admin-row ${item.active ? "is-ok" : "is-off"}"><span class="ds-admin-row-dot" aria-hidden="true"></span>` +
      `<div class="ds-admin-row-body"><div class="ds-admin-row-title"><strong>${e(item.display_name)}</strong><span class="secondary">${e(item.account)}</span>${tag(item.is_admin ? "管理员" : "成员")}</div>` +
      `<div class="ds-admin-row-meta">用户组：${e(groupName)}</div></div>` +
      `<div class="ds-admin-row-side"><div class="live-row-actions">${btn("配置", "edit-user", item.id)}${btn("有效权限", "admin-user-access", item.id)}${btn("重置密码", "admin-reset-password", item.id)}${btn("生成重置码", "admin-issue-reset-code", item.id)}${btn(item.active ? "停用" : "启用", "toggle-user", item.id)}</div></div></li>`;
  };
  const groupRow = item => `<li class="ds-admin-row"><span class="ds-admin-row-dot" aria-hidden="true"></span>` +
    `<div class="ds-admin-row-body"><div class="ds-admin-row-title"><strong>${e(item.name)}</strong>${tag(`${item.allow_actions.length} 项允许`)}${tag(`${item.deny_actions.length} 项禁用`)}</div>` +
    `<div class="ds-admin-row-meta">GPU ${item.quota.gpu_count || 0} / 并发 ${item.quota.concurrent_jobs || 0}</div></div>` +
    `<div class="ds-admin-row-side"><div class="live-row-actions">${btn("配置", "edit-group", item.id)}${btn("成员", "admin-group-members", item.id)}${btn("共享预算", "gov-group-budget", item.id)}</div></div></li>`;
  const invite = ctx.generatedInvite ? `<div class="notice"><label for="invite-url">邀请链接（仅显示本次）</label><div class="heading-actions"><input id="invite-url" class="input" readonly value="${e(ctx.generatedInvite)}"/>${btn("复制", "admin-copy-invite")}${btn("关闭", "admin-hide-invite")}</div></div>` : "";
  const resetCode = ctx.generatedResetCode ? `<div class="notice"><label for="reset-code">重置码（仅显示本次，15 分钟内有效）：${e(ctx.generatedResetCode.account)}</label><div class="heading-actions"><input id="reset-code" class="input" readonly value="${e(ctx.generatedResetCode.code)}"/>${btn("复制", "admin-copy-reset-code")}${btn("关闭", "admin-hide-reset-code")}</div></div>` : "";
  const filtered = ctx.q || ["group_id", "user_status"].some(key => ctx.params?.get(key));
  const filters = groups ? "" : `<select class="select filter-select" data-query-filter="group_id" aria-label="用户组筛选">${options([["", "全部用户组"], ...ctx.groups.map(group => [group.id, group.name])], ctx.params?.get("group_id") || "")}</select><select class="select filter-select" data-query-filter="user_status" aria-label="用户状态">${options([["", "全部状态"], ["active", "启用"], ["disabled", "停用"]], ctx.params?.get("user_status") || "")}</select>`;
  const invitationStatusLabels = { active: "未使用", used: "已使用", expired_grace: "已过期（宽限期内）", expired: "已过期（待清理）", revoked: "已撤销" };
  // 邀请列表宽限期展示与清理口径对齐（stage 28-2，27-3 残留）：选择宽限期后
  // 写 URL 的 grace_days，加载时透传到列表请求；30-2 起三档预设之外可
  // 自定义天数（0–365），由 graceDaysFilter 渲染下拉 + 自定义输入框。
  // 29-1：回显以后端接口返回的 grace_days 为准（ctx.invitationsGraceDays），
  // 与 URL 不一致时以接口返回为准，未返回时回落到 URL 参数。
  const graceFilter = graceDaysFilter(ctx.invitationsGraceDays, ctx.params?.get("grace_days") || "");
  const invitationRows = (ctx.invitations || []).map(item =>
    `<li class="ds-admin-row"><span class="ds-admin-row-dot" aria-hidden="true"></span>` +
    `<div class="ds-admin-row-body"><div class="ds-admin-row-title"><strong>${e(item.workspace_name || "—")}</strong>${tag(item.role === "viewer" ? "查看者" : "编辑者")}${badge(invitationStatusLabels[item.status] || "未使用")}</div>` +
    `<div class="ds-admin-row-meta">使用人：${e(item.used_by_account || "—")} · 过期时间：${date(item.expires_at)}</div></div>` +
    `<div class="ds-admin-row-side">${item.status === "active" ? btn("撤销", "admin-revoke-invitation", item.id) : '<span class="secondary">—</span>'}</div></li>`);
  const invitationSection = groups ? "" : sectionCard("注册邀请",
    invitationRows.length ? `<ul class="ds-admin-rows">${invitationRows.join("")}</ul>`
      : `<div class="empty-state"><div class="empty-icon">${icon("data", 24)}</div><h3>暂无注册邀请</h3></div>`,
    graceFilter);
  const rowsHtml = items.length ? `<ul class="ds-admin-rows">${items.map(item => groups ? groupRow(item) : userRow(item)).join("")}</ul>`
    : `<div class="empty-state"><div class="empty-icon">${icon("data", 24)}</div><h3>${filtered ? (groups ? "没有符合筛选条件的用户组" : "没有符合筛选条件的用户") : (groups ? "暂无用户组" : "暂无用户")}</h3></div>`;
  const subtitle = groups ? `共 ${total} 个用户组` : `共 ${total} 位用户`;
  return dsPageHeader("用户管理", subtitle, (groups ? "" : btn("邀请注册", "modal", "invite-new")) + btn(groups ? "新增用户组" : "新增用户", "modal", groups ? "group-new" : "user-new", "primary")) + invite + resetCode +
    `<div class="tabs"><a class="tab ${!groups ? "active" : ""}" href="#/admin/users">用户</a><a class="tab ${groups ? "active" : ""}" href="#/admin/users?tab=groups">用户组</a></div>` +
    `<div class="ds-filter-bar">${toolbar(ctx.q, filters)}</div>` + rowsHtml + pager(ctx.data.pagination) + invitationSection;
}

export function renderSessions(ctx) {
  const items = ctx.data.data || [];
  const current = items.find(item => item.current);
  const stats = `<section class="live-stat-strip">${[["在线会话", String(items.length)], ["当前会话", current ? `${current.user_display_name}（${current.user_account}）` : "—"]].map(([label, value]) => `<div><span>${label}</span><strong>${e(value)}</strong></div>`).join("")}</section>`;
  // 58-7 会话管理页大改（58-4 残留）：七列表格改为行列表（与 58-4 用户
  // 管理同款：状态点 + 名称行 + 元数据行 + 右侧操作区），密集表格清理；
  // 登录时间/最后活跃/过期时间/客户端四项并进元数据行（带标签，缺失
  // 显示“—”），当前会话只给标签、不出现踢出按钮；筛选栏收进
  // .ds-filter-bar 白底横条，统计条与空态口径不变。
  const sessionRow = item => {
    const client = item.client_ip || item.client_agent
      ? [item.client_ip || "—", item.client_agent ? clientAgent(item.client_agent) : ""].filter(Boolean).join(" ")
      : "—";
    return `<li class="ds-admin-row ${item.current ? "is-ok" : ""}"><span class="ds-admin-row-dot" aria-hidden="true"></span>` +
      `<div class="ds-admin-row-body"><div class="ds-admin-row-title"><strong>${e(item.user_display_name)}</strong><span class="secondary">${e(item.user_account)}</span>${item.current ? tag("当前会话") : badge("在线")}</div>` +
      `<div class="ds-admin-row-meta">登录时间 ${date(item.created_at)} · 最后活跃 ${date(item.last_active_at)} · 过期时间 ${date(item.expires_at)} · 客户端 ${client}</div></div>` +
      `<div class="ds-admin-row-side">${item.current ? '<span class="secondary">—</span>' : btn("踢出", "admin-revoke-session", item.id)}</div></li>`;
  };
  // 按用户筛选与按账号/姓名搜索（stage 25-2，27-2 改按输入搜索加载）：
  // 用户下拉只放与 user_q 匹配的第一页（20 条），已选中的用户置顶
  // 回显；匹配超出 20 条时提示继续输入缩小范围。user_id 与 q 一起
  // 经 URL 参数透传到 /admin/sessions 请求；带筛选时空态区分。
  const filtered = ctx.q || ctx.params?.get("user_id");
  const user_q = ctx.params?.get("user_q") || "";
  const selectedId = ctx.params?.get("user_id") || "";
  const selected = ctx.selectedSessionUser;
  const shown = [...(ctx.sessionUsers || [])];
  if (selected && !shown.some(user => user.id === selected.id)) shown.unshift(selected);
  const filters = `<input class="input" data-live-filter="user_q" aria-label="搜索用户" placeholder="输入账号或姓名筛选用户" value="${e(user_q)}"/>` +
    `<select class="select filter-select" data-query-filter="user_id" aria-label="用户筛选">${options([["", "全部用户"], ...shown.map(user => [user.id, `${user.display_name}（${user.account}）`])], selectedId)}</select>` +
    ((ctx.sessionUsersTotal || 0) > (ctx.sessionUsers || []).length ? `<span class="secondary">仅显示前 ${(ctx.sessionUsers || []).length} 个匹配用户，继续输入可缩小范围</span>` : "");
  const rowsHtml = items.length ? `<ul class="ds-admin-rows">${items.map(sessionRow).join("")}</ul>`
    : `<div class="empty-state"><div class="empty-icon">${icon("data", 24)}</div><h3>${filtered ? "没有符合筛选条件的会话" : "暂无在线会话"}</h3></div>`;
  return dsPageHeader("会话管理", "", btn("刷新", "refresh")) + stats +
    `<div class="ds-filter-bar">${toolbar(ctx.q, filters, "搜索用户账号或姓名")}</div>` + rowsHtml + pager(ctx.data.pagination);
}

// 最近一次清理失败记录 → 对账页的 ctx.storageFailed（stage 32-5，31-3 残留）：
// 失败清单持久化在 storage.reconcile 审计事件详情里，对账页进页时经
// latest-failures 接口读回；无记录、最近一次清理无失败且剩余数为 0、或
// 空间不符时返回 null；失败与跳过清单均为空、但核对后的剩余数仍大于 0
// 时仍返回记录（stage 40-3，34-2 残留），供对账页单独展示剩余数提示；
// 只认同一空间的记录。
export const storageFailedFromLatest = (record, workspaceId) => {
  if (!record || record.workspace_id !== workspaceId) return null;
  const failed = Array.isArray(record.failed) ? record.failed : [];
  const skipped = Array.isArray(record.skipped_failed) ? record.skipped_failed : [];
  const remaining = record.remaining_orphan_count || 0;
  if (!failed.length && !skipped.length && remaining <= 0) return null;
  return { workspace_id: workspaceId, failed, skipped_failed: skipped,
    deleted_count: record.deleted_count || 0,
    remaining_orphan_count: remaining };
};

export function renderStorageReconcile(ctx) {
  // 存储对账管理页（stage 25-5，24-1 残留）：管理端调用已有
  // POST /admin/workspaces/{id}/storage/reconcile 接口；进页即自动
  // dry_run 预览孤儿文件，确认清理走二次确认弹窗（必填勾选）。
  const spaces = ctx.workspaces || [];
  const selectedId = ctx.workspace?.id || "";
  const selected = spaces.find(space => space.id === selectedId);
  const result = ctx.storageReconcile || null;
  if (!spaces.length) return pageHeader("存储对账", "", btn("刷新", "refresh")) + '<div class="empty-state">暂无工作空间</div>';
  const filters = `<select class="select filter-select" data-query-filter="workspace" aria-label="工作空间选择">${options(spaces.map(space => [space.id, space.name]), selectedId)}</select>`;
  // 跳过暂存数（stage 36-3）：后端只返回前 100 条 skipped 清单并另附
  // skipped_count 全量总数，统计条与提示都读总数；旧响应无该字段时回落列表长度。
  const skippedCount = result.skipped_count ?? (result.skipped || []).length;
  const missing = result ? (result.missing || []) : [];
  // 缺失记账数（stage 37-1）：后端只返回前 100 条 missing 清单并另附
  // missing_count 全量总数，统计条与提示都读总数；旧响应无该字段时回落列表长度。
  const missingCount = result ? (result.missing_count ?? missing.length) : 0;
  const stats = result ? `<section class="live-stat-strip">${[["孤儿文件", String(result.orphan_count)], ["孤儿占用空间", formatSize(result.orphan_size_bytes)], ["缺失记账", String(missingCount)], ["跳过暂存文件", String(skippedCount)]].map(([label, value]) => `<div><span>${label}</span><strong>${e(value)}</strong></div>`).join("")}</section>` : "";
  if (!result) return pageHeader("存储对账", "", btn("刷新", "refresh")) + `<div class="toolbar">${filters}</div>` + '<div class="empty-state">正在对账…</div>';
  // 孤儿列表分页（stage 28-4）：后端已按每页 100 条返回当前页，
  // 本页直接渲染；翻页走通用 pager（page 参数即孤儿页码）。
  // 58-7 存储对账页大改（58-4 残留）：孤儿/缺失记账/上次清理失败三张
  // 密集表格改为行列表（58-4 管理端同款 ds-admin-rows：文件名为标题
  // 行、大小/失败原因为元数据行）；超 100 个孤儿仍只显示本页 100 个
  // 并走翻页器，缺失记账仍只显示前 20 条并注明总数；空态文案不变。
  const shown = result.orphans || [];
  const orphanRowsHtml = shown.length ? `<ul class="ds-admin-rows">${shown.map(item =>
    `<li class="ds-admin-row"><span class="ds-admin-row-dot" aria-hidden="true"></span>` +
    `<div class="ds-admin-row-body"><div class="ds-admin-row-title"><span class="live-source" title="${e(item.storage_key)}">${e(item.storage_key)}</span></div>` +
    `<div class="ds-admin-row-meta">大小 ${formatSize(item.size_bytes)}</div></div></li>`).join("")}</ul>`
    : `<div class="empty-state"><div class="empty-icon">${icon("data", 24)}</div><h3>暂无孤儿文件</h3></div>`;
  const orphanPager = result.orphan_count > 0 ? pager({ total: result.orphan_count, page: ctx.page || 1, page_size: 100 }, "个") : "";
  const missingSection = missing.length ? `<div class="section-heading"><h2>缺失记账（仅报告，不处理）</h2></div>` +
    `<ul class="ds-admin-rows">${missing.slice(0, 20).map(key =>
      `<li class="ds-admin-row"><span class="ds-admin-row-dot" aria-hidden="true"></span>` +
      `<div class="ds-admin-row-body"><div class="ds-admin-row-title"><span class="live-source" title="${e(key)}">${e(key)}</span></div></div></li>`).join("")}</ul>` +
    (missingCount > 20 ? `<div class="notice">仅显示前 20 条，共 ${missingCount} 条。</div>` : "") : "";
  const skippedNote = skippedCount ? `<div class="notice">进行中的上传暂存文件 ${skippedCount} 个，已跳过（不清理）；中断上传残留仍由工作空间删除兜底清理。</div>` : "";
  // 上次清理失败（stage 31-3，28-4 残留）：失败清单附异常类型与原因摘要，
  // 与提示里的“本次失败 N 个”区分；跳过的失败文件单列说明，重复清理
  // 默认不再重试；只认同一空间的上次结果，换空间后不显示。
  // stage 34-2：分区下方附上次清理结束时的剩余孤儿数（latest-failures
  // 返回的 remaining_orphan_count 已按磁盘现状核对，见 33-2 残留）。
  const failedInfo = ctx.storageFailed?.workspace_id === selectedId && (ctx.storageFailed.failed || []).length
    ? `<div class="section-heading"><h2>上次清理失败（原因附后）</h2></div>` +
      `<ul class="ds-admin-rows">${ctx.storageFailed.failed.map(failedItem =>
        `<li class="ds-admin-row is-bad"><span class="ds-admin-row-dot" aria-hidden="true"></span>` +
        `<div class="ds-admin-row-body"><div class="ds-admin-row-title"><span class="live-source" title="${e(failedItem.storage_key)}">${e(failedItem.storage_key)}</span></div>` +
        `<div class="ds-admin-row-meta">${e(failedItem.error_type || "—")}${failedItem.reason ? `：${e(failedItem.reason)}` : ""}</div></div></li>`).join("")}</ul>` +
      ((ctx.storageFailed.skipped_failed || []).length ? `<div class="notice">已跳过上次失败的 ${ctx.storageFailed.skipped_failed.length} 个文件，重复清理时默认不再重试；取消勾选可重新尝试。</div>` : "") +
      ((ctx.storageFailed.remaining_orphan_count || 0) > 0 ? `<div class="notice">上次清理结束时仍剩余 ${ctx.storageFailed.remaining_orphan_count} 个孤儿文件（已按磁盘现状核对）。</div>` : "")
    : "";
  // stage 40-3（34-2 残留）：失败清单为空时不渲染“上次清理失败”分区，
  // 但核对后的剩余数仍大于 0 时单独展示一行剩余数提示（失败文件经其他
  // 路径被删后分区消失，剩余数也不应跟着消失）；剩余数为 0 时不显示。
  const remainingOnly = ctx.storageFailed?.workspace_id === selectedId
    && !(ctx.storageFailed.failed || []).length
    && (ctx.storageFailed.remaining_orphan_count || 0) > 0
    ? `<div class="notice">上次清理结束时仍剩余 ${ctx.storageFailed.remaining_orphan_count} 个孤儿文件（已按磁盘现状核对）。</div>`
    : "";
  // stage 41-2（40-3 残留）：失败清单为空时不渲染“上次清理失败”分区，
  // 但跳过清单非空时单独展示一行跳过说明（失败文件经其他路径被删后
  // 分区消失，跳过说明也不应跟着消失）；失败仍在时跳过说明仍在分区
  // 内展示、不重复。确认清理弹窗的跳过选项仍只读 failed 列表。
  const skippedOnly = ctx.storageFailed?.workspace_id === selectedId
    && !(ctx.storageFailed.failed || []).length
    && (ctx.storageFailed.skipped_failed || []).length
    ? `<div class="notice">已跳过上次失败的 ${ctx.storageFailed.skipped_failed.length} 个文件，重复清理时默认不再重试；取消勾选可重新尝试。</div>`
    : "";
  const cleanup = result.orphan_count > 0 ? btn("确认清理", "admin-reconcile-storage", selectedId, "primary") : "";
  return pageHeader("存储对账", "", btn("刷新", "refresh")) + `<div class="toolbar">${filters}</div>` + stats +
    `<div class="section-heading"><h2>孤儿文件${selected ? ` · ${e(selected.name)}` : ""}</h2>${cleanup}</div>` +
    orphanRowsHtml + orphanPager + missingSection + skippedNote + failedInfo + remainingOnly + skippedOnly;
}

