// Stage 29-1 邀请列表接口返回当前生效的 grace_days（28-2 残留）：两处
// 邀请列表的宽限期选择器按接口返回的 grace_days 回显，与 URL 不一致时以
// 接口返回为准；接口未返回时回落到 URL 参数，仍无有效值时选中默认 7 天。
import test from "node:test";
import assert from "node:assert/strict";
import { renderUsers } from "../live/pages/admin.js";
import { renderSpace } from "../live/pages/overview.js";
import { graceDaysSelected } from "../live/components.js";

const workspace = { id: "w1", name: "研发组", owner_id: "u1" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "",
  session: { user: { id: "u1", display_name: "管理", account: "admin", is_admin: true },
    access: { actions: ["services.write", "members.manage", "training.read", "training.write", "resources.manage", "assistants.use", "datasets.read", "models.read"], quota: {}, role: "admin" } },
  access: { actions: ["services.write", "members.manage", "training.read", "training.write", "resources.manage", "assistants.use", "datasets.read", "models.read"], quota: {}, role: "admin" },
  templates: [], data: {} };
const pagination = { total: 0, page: 1, page_size: 20 };

test("graceDaysSelected：接口返回优先于 URL，默认 7 天对应空选项", () => {
  assert.equal(graceDaysSelected(0, "30"), "0");
  assert.equal(graceDaysSelected(30, "0"), "30");
  assert.equal(graceDaysSelected(7, "0"), "");
  assert.equal(graceDaysSelected(undefined, "30"), "30");
  assert.equal(graceDaysSelected(null, ""), "");
  assert.equal(graceDaysSelected("30", "0"), "0");
  assert.equal(graceDaysSelected(14, "30"), "custom");
  assert.equal(graceDaysSelected(14, ""), "custom");
});

test("用户管理页：接口返回的 grace_days 优先于 URL 回显", () => {
  const invitations = [
    { id: "inv_1", workspace_name: "研发组", role: "editor", status: "expired_grace", used_by_account: null, expires_at: "2026-11-25T00:00:00Z" },
  ];
  const ctx = { ...base, tab: "users", groups: [], invitations, invitationsGraceDays: 0,
    params: new URLSearchParams("grace_days=30"), data: { data: [], pagination } };
  const html = renderUsers(ctx);
  assert.ok(html.includes('<option value="0" selected'), "接口返回 0 天时应选中无宽限期，即使 URL 是 30 天");
  const picked = renderUsers({ ...ctx, invitationsGraceDays: 7, params: new URLSearchParams("grace_days=0") });
  assert.ok(picked.includes('<option value="" selected'), "接口返回 7 天时应选中默认，即使 URL 是 0 天");
  const fallback = renderUsers({ ...ctx, invitationsGraceDays: undefined, params: new URLSearchParams("grace_days=30") });
  assert.ok(fallback.includes('<option value="30" selected'), "接口未返回时应回落到 URL 参数回显");
});

test("用户空间页：接口返回的 grace_days 优先于 URL 回显", () => {
  const invites = [
    { id: "win_1", code_preview: "aaaa1111…", role: "editor", require_approval: false, max_uses: null, used_count: 0, expires_at: "2026-11-25T00:00:00Z", revoked_at: null, status: "expired_grace" },
  ];
  const ctx = { ...base, path: "/space", invitesGraceDays: 30,
    params: new URLSearchParams("grace_days=0"),
    data: { members: { data: [], pagination }, invites, joinRequests: [] } };
  const html = renderSpace(ctx);
  assert.ok(html.includes('<option value="30" selected'), "接口返回 30 天时应选中 30 天，即使 URL 是 0 天");
  const fallback = renderSpace({ ...ctx, invitesGraceDays: undefined, params: new URLSearchParams("grace_days=0") });
  assert.ok(fallback.includes('<option value="0" selected'), "接口未返回时应回落到 URL 参数回显");
});
