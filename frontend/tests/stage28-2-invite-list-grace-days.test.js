// Stage 28-2 邀请列表接口接受 grace_days 参数（27-3 残留）：两处邀请
// 列表新增宽限期选择器（默认 7 天 / 无宽限期 / 30 天），经 data-query-filter
// 写入 URL 的 grace_days，加载时透传到列表请求，展示与清理口径对齐。
import test from "node:test";
import assert from "node:assert/strict";
import { renderUsers } from "../live/pages/admin.js";
import { renderSpace } from "../live/pages/overview.js";

const workspace = { id: "w1", name: "研发组", owner_id: "u1" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "",
  session: { user: { id: "u1", display_name: "管理", account: "admin", is_admin: true },
    access: { actions: ["services.write", "members.manage", "training.read", "training.write", "resources.manage", "assistants.use", "datasets.read", "models.read"], quota: {}, role: "admin" } },
  access: { actions: ["services.write", "members.manage", "training.read", "training.write", "resources.manage", "assistants.use", "datasets.read", "models.read"], quota: {}, role: "admin" },
  templates: [], data: {} };
const pagination = { total: 0, page: 1, page_size: 20 };

test("用户管理页：注册邀请列表有宽限期选择器，默认 7 天，显式值回显选中", () => {
  const invitations = [
    { id: "inv_1", workspace_name: "研发组", role: "editor", status: "expired_grace", used_by_account: null, expires_at: "2026-11-25T00:00:00Z" },
  ];
  const ctx = { ...base, tab: "users", groups: [], invitations, data: { data: [], pagination } };
  const html = renderUsers(ctx);
  assert.ok(html.includes('data-query-filter="grace_days"'), "缺宽限期选择器");
  assert.ok(html.includes("默认宽限期（7 天）"), "缺默认 7 天选项");
  assert.ok(html.includes("无宽限期（0 天）"), "缺 0 天选项");
  assert.ok(html.includes("宽限期 30 天"), "缺 30 天选项");
  assert.ok(html.includes('<option value="" selected'), "未传 grace_days 时应选中默认 7 天");
  const picked = renderUsers({ ...ctx, params: new URLSearchParams("grace_days=0") });
  assert.ok(picked.includes('<option value="0" selected'), "grace_days=0 时应回显选中无宽限期");
});

test("用户空间页：空间邀请码列表有宽限期选择器，显式值回显选中", () => {
  const invites = [
    { id: "win_1", code_preview: "aaaa1111…", role: "editor", require_approval: false, max_uses: null, used_count: 0, expires_at: "2026-11-25T00:00:00Z", revoked_at: null, status: "expired_grace" },
  ];
  const ctx = { ...base, path: "/space", data: { members: { data: [], pagination }, invites, joinRequests: [] } };
  const html = renderSpace(ctx);
  assert.ok(html.includes('data-query-filter="grace_days"'), "缺宽限期选择器");
  assert.ok(html.includes('<option value="" selected'), "未传 grace_days 时应选中默认 7 天");
  const picked = renderSpace({ ...ctx, params: new URLSearchParams("grace_days=30") });
  assert.ok(picked.includes('<option value="30" selected'), "grace_days=30 时应回显选中 30 天");
  assert.ok(picked.includes("已过期（宽限期内）"), "宽限期内过期仍显示宽限期内文案");
});
