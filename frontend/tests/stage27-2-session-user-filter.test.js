// Stage 27-2 会话页用户筛选下拉改分页/搜索加载（25-2 残留）：管理端
// 会话页不再取用户全量，下拉只放与输入匹配的第一页用户（20 条），已选
// 中的用户单查一条置顶回显；匹配超出 20 条时提示继续输入缩小范围。
import test from "node:test";
import assert from "node:assert/strict";
import { renderSessions } from "../live/pages/admin.js";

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
const users = [
  { id: "usr_1", account: "owner", display_name: "管理员" },
  { id: "usr_2", account: "member", display_name: "成员" },
];
const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              params: new URLSearchParams(), q: "",
              sessionUsers: users, sessionUsersTotal: 2, selectedSessionUser: null,
              data: { data: sessions, pagination: { page: 1, page_size: 20, total: 2 } } };

test("会话页用户筛选改为输入搜索：搜索框回显输入，下拉只放匹配的第一页用户", () => {
  const html = renderSessions({ ...ctx, params: new URLSearchParams("user_q=member") });
  assert.ok(html.includes('data-query-filter="user_q"'), "缺用户搜索输入框");
  assert.ok(html.includes('value="member"'), "搜索输入框应回显当前搜索词");
  assert.ok(html.includes('placeholder="输入账号或姓名筛选用户"'));
  assert.ok(html.includes('data-query-filter="user_id"'), "缺用户筛选下拉");
  assert.ok(html.includes("成员（member）"), "下拉应放匹配到的用户");
  assert.ok(!html.includes("仅显示前"), "匹配未超 20 条时不应提示截断");
});

test("已选中的用户不在搜索页时置顶回显并保持选中", () => {
  // 搜索词只匹配到成员，但已选中的是管理员：管理员应置顶出现并选中。
  const html = renderSessions({ ...ctx,
    params: new URLSearchParams("user_q=member&user_id=usr_1"),
    sessionUsers: [users[1]], sessionUsersTotal: 1, selectedSessionUser: users[0] });
  assert.ok(html.includes("管理员（owner）"), "已选中用户不在搜索页时应置顶回显");
  assert.ok(html.includes('<option value="usr_1" selected'), "已选中用户应保持选中");
  assert.ok(html.indexOf("管理员（owner）") < html.indexOf("成员（member）"), "已选中用户应排在最前");
});

test("匹配用户超过一页时提示继续输入缩小范围，空态仍按筛选区分", () => {
  const html = renderSessions({ ...ctx, sessionUsers: users, sessionUsersTotal: 25 });
  assert.ok(html.includes("仅显示前 2 个匹配用户，继续输入可缩小范围"));
  const empty = { data: [], pagination: { page: 1, page_size: 20, total: 0 } };
  assert.ok(renderSessions({ ...ctx, data: empty }).includes("暂无在线会话"));
  assert.ok(renderSessions({ ...ctx, data: empty, params: new URLSearchParams("user_id=usr_2"), selectedSessionUser: users[1] }).includes("没有符合筛选条件的会话"));
});
