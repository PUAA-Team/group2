// Stage 23-2 工作空间邀请链接/邀请码闭环：
// 空间邀请列表按真实状态显示（有效/已过期/已用完/已撤销），仅有效邀请可撤销；
// 用户管理页新增注册邀请列表（状态/使用人/撤销）；
// 通过邀请码加入时，需审核的申请提交后明确提示等待审核。
import test from "node:test";
import assert from "node:assert/strict";
import { renderUsers } from "../live/pages/admin.js";
import { renderSpace } from "../live/pages/overview.js";
import { administrationAction, saveAdministration } from "../live/administration.js";

const workspace = { id: "w1", name: "研发组", owner_id: "u1" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "",
  session: { user: { id: "u1", display_name: "管理", account: "admin", is_admin: true },
    access: { actions: ["services.write", "members.manage", "training.read", "training.write", "resources.manage", "assistants.use", "datasets.read", "models.read"], quota: {}, role: "admin" } },
  access: { actions: ["services.write", "members.manage", "training.read", "training.write", "resources.manage", "assistants.use", "datasets.read", "models.read"], quota: {}, role: "admin" },
  templates: [], data: {} };
const pagination = { total: 0, page: 1, page_size: 20 };

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}
const count = (html, needle) => html.split(needle).length - 1;

test("空间邀请码：四种状态徽标区分，仅有效邀请显示撤销按钮", () => {
  const invites = [
    { id: "win_1", code_preview: "aaaa1111…", role: "editor", require_approval: false, max_uses: null, used_count: 0, expires_at: "2026-12-01T00:00:00Z", revoked_at: null, status: "active" },
    { id: "win_2", code_preview: "bbbb2222…", role: "viewer", require_approval: false, max_uses: null, used_count: 0, expires_at: "2026-11-01T00:00:00Z", revoked_at: null, status: "expired" },
    { id: "win_3", code_preview: "cccc3333…", role: "editor", require_approval: true, max_uses: 1, used_count: 1, expires_at: "2026-12-01T00:00:00Z", revoked_at: null, status: "exhausted" },
    { id: "win_4", code_preview: "dddd4444…", role: "viewer", require_approval: false, max_uses: null, used_count: 0, expires_at: "2026-12-01T00:00:00Z", revoked_at: "2026-11-27T00:00:00Z", status: "revoked" },
  ];
  const ctx = { ...base, path: "/space", data: { members: { data: [], pagination }, invites, joinRequests: [] } };
  const html = check(renderSpace(ctx), "用户空间邀请状态");
  assert.ok(html.includes("有效") && html.includes("已过期") && html.includes("已用完") && html.includes("已撤销"), "四种状态徽标都应出现");
  assert.equal(count(html, "admin-revoke-space-invite"), 1, "只有有效邀请可撤销");
  assert.ok(html.includes("0 / 不限") && html.includes("1 / 1"), "使用次数应显示已用/上限");
});

test("用户管理页：注册邀请列表显示状态与使用人，仅未使用可撤销", () => {
  const invitations = [
    { id: "inv_1", workspace_name: "研发组", role: "editor", status: "active", used_by_account: null, expires_at: "2026-11-30T00:00:00Z" },
    { id: "inv_2", workspace_name: "研发组", role: "viewer", status: "used", used_by_account: "lisi", expires_at: "2026-11-30T00:00:00Z" },
    { id: "inv_3", workspace_name: "研发组", role: "editor", status: "expired", used_by_account: null, expires_at: "2026-11-01T00:00:00Z" },
    { id: "inv_4", workspace_name: "研发组", role: "viewer", status: "revoked", used_by_account: null, expires_at: "2026-11-30T00:00:00Z" },
  ];
  const ctx = { ...base, tab: "users", groups: [], invitations, data: { data: [], pagination } };
  const html = check(renderUsers(ctx), "用户管理注册邀请");
  assert.ok(html.includes("注册邀请"), "应有注册邀请区标题");
  assert.ok(html.includes("未使用") && html.includes("已使用") && html.includes("已过期") && html.includes("已撤销"), "四种注册邀请状态都应出现");
  assert.ok(html.includes("lisi"), "已使用邀请应显示使用人账号");
  assert.equal(count(html, "admin-revoke-invitation"), 1, "只有未使用的注册邀请可撤销");
  const empty = check(renderUsers({ ...ctx, invitations: [] }), "用户管理无注册邀请");
  assert.ok(empty.includes("暂无注册邀请"), "无注册邀请时应显示区分空态");
  const groupsTab = check(renderUsers({ ...ctx, tab: "groups", data: { data: [], pagination } }), "用户组页");
  assert.ok(!groupsTab.includes("注册邀请"), "用户组页不应出现注册邀请区");
});

test("通过邀请码加入：需审核申请提交后提示等待审核，已是成员提示已加入", async () => {
  const calls = [];
  const apiFor = (status) => ({ request: async (path, options) => { calls.push(path); return { data: { status, workspace_id: "w1" } }; } });
  const joinForm = new FormData();
  joinForm.set("code", "inv_secret_123456");

  const pendingCtx = { origin: "https://example.test", workspace: { id: "w1" }, ui: {} };
  const pendingRes = await saveAdministration(apiFor("pending"), { kind: "workspace-join", workspaceId: "w1" }, joinForm, pendingCtx);
  assert.equal(pendingRes.toast, "申请已提交，等待管理员审核");
  assert.equal(pendingCtx.ui.workspaceId, undefined, "待审核时不应切换空间");

  const joinedCtx = { origin: "https://example.test", workspace: { id: "w1" }, ui: {} };
  const joinedRes = await saveAdministration(apiFor("joined"), { kind: "workspace-join", workspaceId: "w1" }, joinForm, joinedCtx);
  assert.equal(joinedRes.toast, undefined, "直接加入沿用默认已保存提示");
  assert.equal(joinedCtx.ui.workspaceId, "w1");

  const memberCtx = { origin: "https://example.test", workspace: { id: "w1" }, ui: {} };
  const memberRes = await saveAdministration(apiFor("already_member"), { kind: "workspace-join", workspaceId: "w1" }, joinForm, memberCtx);
  assert.equal(memberRes.toast, "你已是该空间成员");
});

test("撤销注册邀请：调用管理端撤销接口并刷新", async () => {
  const calls = [];
  const api = { request: async (path, options) => { calls.push({ path, ...options }); return { data: {} }; } };
  let loaded = false;
  const handled = await administrationAction("admin-revoke-invitation", "inv_9",
    { api, ctx: { workspace: { id: "w1" }, data: {} }, openModal: () => {}, render: () => {}, load: async () => { loaded = true; }, toast: () => {} });
  assert.equal(handled, true);
  assert.equal(calls[0].path, "/admin/invitations/inv_9/revoke");
  assert.equal(calls[0].method, "POST");
  assert.equal(loaded, true, "撤销后应刷新列表");
});
