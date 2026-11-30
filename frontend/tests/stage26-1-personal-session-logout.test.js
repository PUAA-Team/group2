// Stage 26-1 个人会话退出二次确认（25-2 残留）：个人会话页“退出该设备”
// 不再直接调 DELETE，改为先弹二次确认弹窗（与管理端踢出一致：会话信息 +
// 必填勾选），确认后才调 DELETE /auth/sessions/{id}；当前会话仍只显示
// “当前会话”不出现退出按钮。
import test from "node:test";
import assert from "node:assert/strict";
import { renderSpace } from "../live/pages/overview.js";
import { administrationDialog, saveAdministration } from "../live/administration.js";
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
const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              data: { data: sessions, pagination: { page: 1, page_size: 20, total: 2 } } };

test("个人会话表只在非当前会话行显示退出按钮", () => {
  const html = renderSpace({
    workspace: { id: "ws1", name: "测试空间", owner_id: "u1" },
    workspaces: [{ id: "ws1", name: "测试空间" }],
    session: { user: { id: "u1", display_name: "李工" }, access: { actions: ["workspaces.create"] } },
    access: { actions: ["training.read"], quota: { gpu_count: 1, concurrent_jobs: 2, storage_gib: 10 } },
    data: { sessions },
  });
  assert.ok(html.includes('data-action="session-revoke" data-id="ses_2"'), "其他设备应有退出按钮");
  assert.ok(!html.includes('data-action="session-revoke" data-id="ses_1"'), "当前会话不应出现退出按钮");
  assert.ok(html.includes("当前会话"));
});

test("退出该设备先弹二次确认：弹窗含会话信息与必填勾选，确认后才调删除接口", async () => {
  const dialog = administrationDialog({ kind: "session-revoke-own-confirm", item: sessions[1] }, ctx);
  assert.equal(dialog.title, "退出该设备");
  assert.equal(dialog.submit, "确认退出");
  assert.ok(dialog.fields.includes("登录时间") && dialog.fields.includes("最后活跃"));
  assert.ok(dialog.fields.includes("10.0.0.2"), "弹窗应展示该会话的客户端 IP");
  assert.ok(dialog.fields.includes('name="confirm_revoke" required'));
  assert.ok(dialog.fields.includes("退出后该设备上的会话立即失效"));
  const rendered = renderDialog({ kind: "session-revoke-own-confirm", item: sessions[1] }, ctx);
  assert.ok(rendered.includes('role="dialog"') && rendered.includes("确认退出"));

  const calls = [];
  const api = { async request(path, opts) { calls.push([path, opts?.method]); return { data: { revoked: true } }; } };
  const unchecked = new FormData();
  await assert.rejects(saveAdministration(api, { kind: "session-revoke-own-confirm", item: sessions[1] }, unchecked, ctx), /请先勾选确认退出该设备/);
  assert.equal(calls.length, 0, "未勾选确认时不应发删除请求");
  const checked = new FormData(); checked.set("confirm_revoke", "on");
  const result = await saveAdministration(api, { kind: "session-revoke-own-confirm", item: sessions[1] }, checked, ctx);
  assert.deepEqual(calls, [["/auth/sessions/ses_2", "DELETE"]]);
  assert.equal(result.toast, "已退出该会话");
});

test("点“退出该设备”只打开确认弹窗，不直接发删除请求", async () => {
  const handlers = {};
  globalThis.document = {
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelector() { return null; },
    createElement() { return {}; },
    getElementById() { return null; },
  };
  const { installEvents } = await import("../live/events.js");
  let opened = null;
  const calls = [];
  const pageCtx = {
    ui: {}, workspace: { id: "ws1" }, epoch: 1, kind: "datasets",
    session: { user: { id: "u1" } }, access: { actions: [] },
    data: { sessions },
  };
  installEvents({
    api: { async request(path, opts) { calls.push([path, opts?.method]); return { data: {} }; } },
    ctx: pageCtx, load: async () => {}, render: () => {}, persist: () => {},
    navigate: () => {}, toast: () => {},
    openModal(kind, item) { opened = [kind, item]; },
    closeModal: () => {},
  });
  const button = { dataset: { action: "session-revoke", id: "ses_2" }, disabled: false, form: null };
  await handlers.click({ target: { closest: () => button } });
  assert.deepEqual(opened, ["session-revoke-own-confirm", sessions[1]]);
  assert.equal(calls.length, 0, "点按钮只应开弹窗，不应直接删会话");
});
