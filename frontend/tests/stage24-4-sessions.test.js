// Stage 24-4 会话管理面：管理端会话页列出用户/登录时间/最后活跃/客户端
// 标识并可踢出他人会话（当前会话不可踢）；个人会话表同步补最后活跃与
// 客户端两列；管理端导航新增“会话管理”入口。
import test from "node:test";
import assert from "node:assert/strict";
import { renderSessions } from "../live/pages/admin.js";
import { renderSpace } from "../live/pages/overview.js";
import { ADMIN_NAV } from "../live/ui/ui.js";

const sessions = [
  { id: "ses_1", user_id: "usr_1", user_account: "owner", user_display_name: "管理员",
    created_at: "2026-11-27T08:00:00Z", last_active_at: "2026-11-27T09:30:00Z",
    expires_at: "2026-11-28T08:00:00Z", client_ip: "127.0.0.1",
    client_agent: "Mozilla/5.0 (Macintosh) Chrome/143.0", current: true },
  { id: "ses_2", user_id: "usr_2", user_account: "member", user_display_name: "成员",
    created_at: "2026-11-27T08:10:00Z", last_active_at: "2026-11-27T08:20:00Z",
    expires_at: "2026-11-28T08:10:00Z", client_ip: "10.0.0.2",
    client_agent: "Mozilla/5.0 (Windows) Firefox/144.0", current: false },
];
const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              data: { data: sessions, pagination: { page: 1, page_size: 20, total: 2 } } };

test("管理端会话页列出用户、登录时间、最后活跃与客户端，当前会话不可踢", () => {
  const html = renderSessions(ctx);
  // 58-7：七列表格改为行列表（58-4 用户管理同款），登录时间/最后活跃/
  // 过期时间/客户端四项并进元数据行（带标签），不再是表头。
  for (const label of ["登录时间", "最后活跃", "过期时间", "客户端"])
    assert.ok(html.includes(label), `缺元数据标签：${label}`);
  assert.ok(html.includes("ds-admin-rows") && html.includes("ds-admin-row"), "会话页应走行列表");
  assert.ok(html.includes("管理员") && html.includes("owner"));
  assert.ok(html.includes("成员") && html.includes("member"));
  assert.ok(html.includes("127.0.0.1") && html.includes("Chrome/143.0"));
  assert.ok(html.includes("10.0.0.2") && html.includes("Firefox/144.0"));
  assert.ok(html.includes("在线会话") && html.includes("当前会话"));
  assert.ok(html.includes('data-action="admin-revoke-session" data-id="ses_2"'));
  assert.ok(!html.includes('data-action="admin-revoke-session" data-id="ses_1"'),
    "当前会话不应出现踢出按钮");
  assert.ok(html.includes('data-action="refresh"'));
});

test("管理端会话页无会话时显示空态", () => {
  const html = renderSessions({ ...ctx, data: { data: [], pagination: { page: 1, page_size: 20, total: 0 } } });
  assert.ok(html.includes("暂无在线会话"));
  assert.ok(!html.includes("admin-revoke-session"));
});

test("会话页转义用户名与客户端标识，不输出未转义标记", () => {
  const evil = "<script>alert(1)</script>";
  const html = renderSessions({ ...ctx, data: { data: [{
    ...sessions[1], user_display_name: evil, user_account: evil, client_agent: evil,
  }], pagination: { page: 1, page_size: 20, total: 1 } } });
  assert.ok(html.includes("&lt;script&gt;"));
  assert.ok(!html.includes("<script>alert(1)</script>"));
});

test("管理端导航含会话管理入口，个人会话表同步展示最后活跃与客户端", () => {
  assert.ok(ADMIN_NAV.some(([label, href]) => label === "会话管理" && href === "/admin/sessions"));
  const html = renderSpace({
    workspace: { id: "ws1", name: "测试空间", owner_id: "u1" },
    workspaces: [{ id: "ws1", name: "测试空间" }],
    session: { user: { id: "u1", display_name: "李工" }, access: { actions: ["workspaces.create"] } },
    access: { actions: ["training.read"], quota: { gpu_count: 1, concurrent_jobs: 2, storage_gib: 10 } },
    data: { sessions: [
      { id: "ses_1", created_at: "2026-11-26T00:00:00Z", last_active_at: "2026-11-26T02:00:00Z",
        expires_at: "2026-11-27T00:00:00Z", client_ip: "127.0.0.1", client_agent: "TestAgent/1.0", current: true },
      { id: "ses_2", created_at: "2026-11-26T01:00:00Z", expires_at: "2026-11-27T01:00:00Z", current: false },
    ] },
  });
  assert.ok(html.includes("最后活跃") && html.includes("客户端"));
  assert.ok(html.includes("127.0.0.1") && html.includes("TestAgent/1.0"));
  assert.ok(html.includes('data-action="session-revoke"'));
});
