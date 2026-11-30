// Stage 58-4 管理端页大改（58 方向二次重做第四阶段）：
// 用户/用户组列表由五列表格改为行列表（状态点 + 名称行 + 元数据行 +
// 右侧操作区），注册邀请区由六列表格改为同一行列表、进 sectionCard
// 卡片；审计列表由八列表格改为带左侧竖线的时间线（结果色点 +
// 操作标签与结果徽标 + 操作者 · 工作空间 · 时间 + 目标/错误码/
// 请求编号）；筛选栏收进 .ds-filter-bar 白底横条；分页、空态、
// 撤销/宽限期/游标翻页口径一律不变。
// 58 铁律：每处改动与旧版有肉眼可见的版式差别（布局结构、信息层级、
// 密度、留白至少两项明显不同），只做卡片重排、只调行高字号不算完成。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { renderUsers } from "../live/pages/admin.js";
import { renderManagement } from "../live/administration.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const tokensCss = readFileSync(join(root, "live", "ui", "tokens.css"), "utf8");
const XSS = "<script>alert(1)</script>";

const workspace = { id: "wsp_1", name: "研发组" };
const session = { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true },
  access: { actions: ["workspaces.create", "members.manage"] } };
const usersBase = { workspace, workspaces: [workspace], session, groups: [], q: "",
  access: { actions: ["members.manage"], quota: {}, role: "admin" }, params: new URLSearchParams(),
  data: { data: [], pagination: { total: 0, page: 1, page_size: 20 } } };

function usersCtx(overrides = {}) {
  return { ...usersBase, ...overrides,
    data: { data: [
      { id: "u2", account: "member", display_name: "成员", is_admin: false, group_id: "g1", active: true },
      { id: "u3", account: "frozen", display_name: "停用用户", is_admin: true, group_id: null, active: false },
    ], pagination: { total: 2, page: 1, page_size: 20 }, ...(overrides.data || {}) },
    groups: [{ id: "g1", name: "研发组" }], ...(overrides.groups !== undefined ? { groups: overrides.groups } : {}) };
}

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("用户行列表：状态点按启用/停用着色，姓名账号同行，元数据行给用户组，五个操作按钮齐全", () => {
  const html = check(renderUsers(usersCtx()), "用户行列表");
  assert.ok(html.includes('<li class="ds-admin-row is-ok">'), "启用用户行状态点应为绿色");
  assert.ok(html.includes('<li class="ds-admin-row is-off">'), "停用用户行状态点应为灰色");
  assert.ok(html.includes('<strong>成员</strong><span class="secondary">member</span>'), "姓名与账号应在同一行两行显示");
  assert.ok(html.includes("用户组：研发组") && html.includes("用户组：未分组"), "元数据行应给用户组（缺失显示未分组）");
  assert.ok(html.includes("共 2 位用户"), "页头副标题应给用户总数");
  for (const action of ["配置", "有效权限", "重置密码", "生成重置码", "停用", "启用"]) assert.ok(html.includes(action), `操作按钮应保留：${action}`);
  assert.ok(html.includes('<div class="ds-filter-bar">'), "筛选栏应收进白底横条");
  assert.ok(html.includes('class="ds-page-header"'), "页头应走 dsPageHeader");
  assert.ok(!html.includes("<table"), "用户列表不再用表格");
  assert.ok(!html.includes("<th>用户</th>") && !html.includes("<th>角色</th>"), "五列表头不应再出现");
});

test("用户组行列表：名称 + 允许/禁用标签，元数据行给配额，三个操作按钮齐全", () => {
  const html = check(renderUsers(usersCtx({ tab: "groups",
    data: { data: [{ id: "g1", name: "研发组", allow_actions: ["training.read"], deny_actions: [], quota: { gpu_count: 2, concurrent_jobs: 3 } }], pagination: { total: 1, page: 1, page_size: 20 } } })), "用户组行列表");
  assert.ok(html.includes('<li class="ds-admin-row">'), "用户组行应走同一行列表");
  assert.ok(html.includes("<strong>研发组</strong>") && html.includes("1 项允许") && html.includes("0 项禁用"), "名称行应给允许/禁用计数标签");
  assert.ok(html.includes("GPU 2 / 并发 3"), "元数据行应给配额");
  assert.ok(html.includes("共 1 个用户组"), "页头副标题应给用户组总数");
  for (const action of ["配置", "成员", "共享预算"]) assert.ok(html.includes(action), `操作按钮应保留：${action}`);
  assert.ok(!html.includes("注册邀请"), "用户组页不应出现注册邀请区");
  assert.ok(!html.includes("<table"), "用户组列表不再用表格");
});

test("注册邀请行列表：进 sectionCard 卡片，宽限期选择器在卡片标题行，四种状态与撤销口径不变", () => {
  const invitations = [
    { id: "inv_1", workspace_name: "研发组", role: "editor", status: "active", used_by_account: null, expires_at: "2026-11-25T00:00:00Z" },
    { id: "inv_2", workspace_name: "研发组", role: "viewer", status: "used", used_by_account: "lisi", expires_at: "2026-11-25T00:00:00Z" },
    { id: "inv_3", workspace_name: "研发组", role: "editor", status: "expired", used_by_account: null, expires_at: "2026-11-25T00:00:00Z" },
    { id: "inv_4", workspace_name: "研发组", role: "editor", status: "revoked", used_by_account: null, expires_at: "2026-11-25T00:00:00Z" },
  ];
  const html = check(renderUsers(usersCtx({ invitations })), "注册邀请行列表");
  assert.ok(html.includes('<section class="card ds-section-card">'), "注册邀请区应进 sectionCard 卡片");
  assert.ok(html.includes("<h2>注册邀请</h2>"), "应有注册邀请区标题");
  assert.ok(html.includes("data-grace-days-select"), "宽限期选择器应在卡片标题行");
  assert.ok(html.includes("未使用") && html.includes("已使用") && html.includes("已过期") && html.includes("已撤销"), "四种注册邀请状态都应出现");
  assert.ok(html.includes("lisi"), "已使用邀请应显示使用人账号");
  assert.ok(html.includes("使用人：lisi") && html.includes("过期时间："), "元数据行应给使用人与过期时间");
  assert.equal(html.split("admin-revoke-invitation").length - 1, 1, "只有未使用的注册邀请可撤销");
  assert.ok(!html.includes("<table"), "注册邀请列表不再用表格");
  const empty = check(renderUsers(usersCtx({ invitations: [] })), "无注册邀请");
  assert.ok(empty.includes("暂无注册邀请"), "无注册邀请时应显示区分空态");
});

function auditCtx(overrides = {}) {
  return { path: "/admin/audit", page: 1, q: "", params: new URLSearchParams(),
    workspaces: [{ id: "ws_1", name: "研发空间" }],
    session: { user: { id: "usr_1", display_name: "管理员" } },
    access: { actions: [] },
    data: { data: [
      { id: "e1", action: "auth.login", actor_name: "管理员", workspace_name: "研发空间", target_id: "usr_1", created_at: "2026-11-27T10:00:00Z", result: "success", error_code: null, request_id: "req_1" },
      { id: "e2", action: "datasets.create", actor_name: "成员", workspace_name: "研发空间", target_id: "dat_1", created_at: "2026-11-27T09:00:00Z", result: "partial", exported_rows: 12, error_code: null, request_id: "req_2" },
      { id: "e3", action: "jobs.create", actor_name: "成员", workspace_name: "研发空间", target_id: "job_1", created_at: "2026-11-27T08:00:00Z", result: "failure", error_code: "VALIDATION_ERROR", request_id: "req_3" },
    ], pagination: { page: 1, page_size: 20, next_cursor: null, has_more: false } }, ...overrides };
}

test("审计时间线：竖线 + 结果色点，操作标签与结果徽标，操作者 · 工作空间 · 时间，目标/错误码/请求编号", () => {
  const html = check(renderManagement(auditCtx()), "审计时间线");
  assert.ok(html.includes('<ol class="ds-audit-timeline">'), "审计列表应为时间线");
  assert.ok(html.includes('<li class="ds-audit-item is-ok">'), "成功事件色点应为绿色");
  assert.ok(html.includes('<li class="ds-audit-item is-partial">'), "部分完成事件色点应为琥珀色");
  assert.ok(html.includes('<li class="ds-audit-item is-bad">'), "失败事件色点应为红色");
  assert.ok(html.includes("登录") && html.includes("新增数据集") && html.includes("创建作业"), "操作标签应为中文");
  assert.ok(html.includes("管理员 · 研发空间") && html.includes("成员 · 研发空间"), "元数据行应给操作者 · 工作空间 · 时间");
  assert.ok(html.includes("已保存") && html.includes("部分完成") && html.includes("失败"), "结果徽标应区分三态");
  assert.ok(html.includes("已导出 12 行"), "部分完成应给导出行数");
  assert.ok(html.includes("目标") && html.includes("usr_1") && html.includes("dat_1"), "目标行应给目标标识");
  assert.ok(html.includes("错误码 VALIDATION_ERROR") && html.includes("req_3"), "失败事件应给错误码与请求编号");
  assert.ok(html.includes("最新操作在前"), "页头副标题应说明时间倒序");
  assert.ok(html.includes('<div class="ds-filter-bar">'), "筛选栏应收进白底横条");
  assert.ok(html.includes("第 1 页"), "审计列表应保留游标翻页器");
  assert.ok(!html.includes("<table"), "审计列表不再用表格");
  assert.ok(!html.includes("<th>时间</th>") && !html.includes("<th>操作</th>"), "八列表头不应再出现");
});

test("审计空态区分：无记录与带筛选无结果文案不同，游标翻页器仍在", () => {
  const empty = check(renderManagement(auditCtx({ data: { data: [], pagination: { page: 1, page_size: 20, next_cursor: null, has_more: false } } })), "审计空");
  assert.ok(empty.includes("暂无操作记录"), "无记录时应显示区分空态");
  const filtered = check(renderManagement(auditCtx({ params: new URLSearchParams("status=failure"),
    data: { data: [], pagination: { page: 1, page_size: 20, next_cursor: null, has_more: false } } })), "审计筛选空");
  assert.ok(filtered.includes("没有符合筛选条件的操作记录"), "带筛选无结果时应提示");
  assert.ok(filtered.includes("第 1 页"), "空态时游标翻页器仍在");
});

test("对抗数据：用户/邀请/审计的注入字符全部转义，不输出未转义标记", () => {
  const users = check(renderUsers(usersCtx({
    data: { data: [{ id: "u9", account: XSS, display_name: XSS, is_admin: false, group_id: null, active: true }], pagination: { total: 1, page: 1, page_size: 20 } },
    invitations: [{ id: "inv_9", workspace_name: XSS, role: "editor", status: "used", used_by_account: XSS, expires_at: "2026-11-25T00:00:00Z" }],
  })), "用户管理对抗数据");
  assert.ok(users.includes("&lt;script&gt;") && !users.includes(XSS), "用户与邀请的注入字符应转义");
  const audit = check(renderManagement(auditCtx({ data: { data: [
    { id: "e9", action: XSS, actor_name: XSS, workspace_name: XSS, target_id: XSS, created_at: null, result: "success", error_code: XSS, request_id: XSS },
  ], pagination: { page: 1, page_size: 20, next_cursor: null, has_more: false } } })), "审计对抗数据");
  assert.ok(audit.includes("&lt;script&gt;") && !audit.includes(XSS), "审计未知操作代码与各字段的注入字符应转义");
});

test("58-4 样式：管理端行列表与审计时间线规则齐全，三档宽度有窄屏规则", () => {
  for (const rule of [".ds-admin-rows", ".ds-admin-row{", ".ds-admin-row-dot", ".ds-admin-row.is-ok .ds-admin-row-dot",
    ".ds-admin-row-title", ".ds-admin-row-meta", ".ds-admin-row-side",
    ".ds-audit-timeline{", ".ds-audit-item{", ".ds-audit-dot", ".ds-audit-item.is-ok .ds-audit-dot",
    ".ds-audit-item.is-partial .ds-audit-dot", ".ds-audit-item.is-bad .ds-audit-dot",
    ".ds-audit-title", ".ds-audit-meta", ".ds-audit-target"]) {
    assert.ok(tokensCss.includes(rule), `tokens.css 应包含 ${rule}`);
  }
  assert.ok(tokensCss.includes(".ds-audit-timeline{list-style:none;margin:0 0 0 4px;padding:0 0 0 var(--space-4);border-left:1px solid var(--line)}"), "时间线应有左侧竖线");
  assert.ok(tokensCss.includes("@media(max-width:767px)"), "应有窄屏断点规则");
  assert.ok(tokensCss.includes(".ds-admin-row{flex-wrap:wrap}"), "窄屏下行列表操作区应换行到底部");
});
