// Stage 27-3 邀请列表“已过期”状态区分宽限期内/外（26-3 残留）：
// 已过期未满默认 7 天宽限期显示“已过期（宽限期内）”，已过宽限期显示
// “已过期（待清理）”；注册邀请与空间邀请同一文案；只有未使用/有效的
// 邀请可撤销，宽限期内外的过期邀请均不可撤销。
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
const count = (html, needle) => html.split(needle).length - 1;

test("用户管理页：注册邀请已过期按宽限期区分展示，均不可撤销", () => {
  const invitations = [
    { id: "inv_1", workspace_name: "研发组", role: "editor", status: "active", used_by_account: null, expires_at: "2026-11-30T00:00:00Z" },
    { id: "inv_2", workspace_name: "研发组", role: "viewer", status: "expired_grace", used_by_account: null, expires_at: "2026-11-25T00:00:00Z" },
    { id: "inv_3", workspace_name: "研发组", role: "editor", status: "expired", used_by_account: null, expires_at: "2026-11-20T00:00:00Z" },
  ];
  const ctx = { ...base, tab: "users", groups: [], invitations, data: { data: [], pagination } };
  const html = renderUsers(ctx);
  assert.ok(html.includes("已过期（宽限期内）"), "宽限期内过期应显示宽限期内");
  assert.ok(html.includes("已过期（待清理）"), "已过宽限期应显示待清理");
  assert.equal(count(html, "admin-revoke-invitation"), 1, "只有未使用的注册邀请可撤销");
});

test("用户空间页：空间邀请已过期按宽限期区分展示，仅有效邀请可撤销", () => {
  const invites = [
    { id: "win_1", code_preview: "aaaa1111…", role: "editor", require_approval: false, max_uses: null, used_count: 0, expires_at: "2026-12-01T00:00:00Z", revoked_at: null, status: "active" },
    { id: "win_2", code_preview: "bbbb2222…", role: "viewer", require_approval: false, max_uses: null, used_count: 0, expires_at: "2026-11-25T00:00:00Z", revoked_at: null, status: "expired_grace" },
    { id: "win_3", code_preview: "cccc3333…", role: "editor", require_approval: false, max_uses: null, used_count: 0, expires_at: "2026-11-20T00:00:00Z", revoked_at: null, status: "expired" },
  ];
  const ctx = { ...base, path: "/space", data: { members: { data: [], pagination }, invites, joinRequests: [] } };
  const html = renderSpace(ctx);
  assert.ok(html.includes("已过期（宽限期内）"), "宽限期内过期应显示宽限期内");
  assert.ok(html.includes("已过期（待清理）"), "已过宽限期应显示待清理");
  assert.equal(count(html, "admin-revoke-space-invite"), 1, "只有有效邀请可撤销");
});
