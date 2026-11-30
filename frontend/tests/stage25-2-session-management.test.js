// Stage 25-2 会话管理完善：管理端会话列表按用户筛选（user_id 下拉）与按
// 账号/姓名搜索（q），带筛选时空态区分；踢出会话改为二次确认弹窗
// （必填勾选），确认后才调 DELETE；另修 24-4 残留真 bug：此前“踢出”按钮
// 的单动作路由被 administrationAction 截获而从未执行，点下无反应。
import test from "node:test";
import assert from "node:assert/strict";
import { renderSessions } from "../live/pages/admin.js";
import { administrationAction, administrationDialog, saveAdministration } from "../live/administration.js";
import { renderDialog } from "../live/dialogs.js";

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
              params: new URLSearchParams(), q: "", sessionUsers: users, sessionUsersTotal: 2,
              data: { data: sessions, pagination: { page: 1, page_size: 20, total: 2 } } };

test("会话页有按用户筛选下拉与账号/姓名搜索框，选中用户后筛选生效", () => {
  const html = renderSessions(ctx);
  assert.ok(html.includes('data-query-filter="user_id"'), "缺用户筛选下拉");
  assert.ok(html.includes("全部用户"));
  assert.ok(html.includes("管理员（owner）") && html.includes("成员（member）"));
  assert.ok(html.includes('placeholder="搜索用户账号或姓名"'));
  assert.ok(html.includes('name="q"'));
  const filtered = renderSessions({ ...ctx, params: new URLSearchParams("user_id=usr_2") });
  assert.ok(filtered.includes('<option value="usr_2" selected'), "选中用户未回显");
  assert.ok(filtered.includes("管理员（owner）"));
});

test("会话页带筛选时空态区分，无筛选时仍显示暂无在线会话", () => {
  const empty = { data: [], pagination: { page: 1, page_size: 20, total: 0 } };
  assert.ok(renderSessions({ ...ctx, data: empty }).includes("暂无在线会话"));
  assert.ok(renderSessions({ ...ctx, data: empty, q: "member" }).includes("没有符合筛选条件的会话"));
  assert.ok(renderSessions({ ...ctx, data: empty, params: new URLSearchParams("user_id=usr_2") }).includes("没有符合筛选条件的会话"));
});

test("踢出会话先弹二次确认：弹窗含用户信息与必填勾选，确认后才调删除接口", async () => {
  const dialog = administrationDialog({ kind: "session-revoke-confirm", item: sessions[1] }, ctx);
  assert.equal(dialog.title, "踢出会话");
  assert.equal(dialog.submit, "确认踢出");
  assert.ok(dialog.fields.includes("成员") && dialog.fields.includes("member"));
  assert.ok(dialog.fields.includes("登录时间") && dialog.fields.includes("10.0.0.2"));
  assert.ok(dialog.fields.includes('name="confirm_revoke" required'));
  const rendered = renderDialog({ kind: "session-revoke-confirm", item: sessions[1] }, ctx);
  assert.ok(rendered.includes('role="dialog"') && rendered.includes("确认踢出"));

  let opened = null;
  const helpers = { api: {}, ctx: { ...ctx }, openModal(kind, item) { opened = [kind, item]; }, render() {}, load() {}, toast() {} };
  assert.equal(await administrationAction("admin-revoke-session", "ses_2", helpers), true);
  assert.deepEqual(opened, ["session-revoke-confirm", sessions[1]]);

  const calls = [];
  const api = { async request(path, opts) { calls.push([path, opts?.method]); return { data: { revoked: true } }; } };
  const unchecked = new FormData();
  await assert.rejects(saveAdministration(api, { kind: "session-revoke-confirm", item: sessions[1] }, unchecked, ctx), /请先勾选确认踢出会话/);
  assert.equal(calls.length, 0, "未勾选确认时不应发删除请求");
  const checked = new FormData(); checked.set("confirm_revoke", "on");
  const result = await saveAdministration(api, { kind: "session-revoke-confirm", item: sessions[1] }, checked, ctx);
  assert.deepEqual(calls, [["/admin/sessions/ses_2", "DELETE"]]);
  assert.equal(result.toast, "已踢出该会话");
});
