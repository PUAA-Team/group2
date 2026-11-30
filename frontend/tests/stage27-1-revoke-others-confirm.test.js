// Stage 27-1 个人会话“踢出其他设备”二次确认（26-1 残留）：个人会话页
// “踢出其他设备”不再直接调 POST /auth/sessions/revoke-others，改为先弹
// 二次确认弹窗（说明将踢出除当前会话外的全部会话、必填勾选），确认后
// 才发请求；与管理端踢出、个人退出二次确认同一交互。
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
const spaceCtx = {
  workspace: { id: "ws1", name: "测试空间", owner_id: "u1" },
  workspaces: [{ id: "ws1", name: "测试空间" }],
  session: { user: { id: "u1", display_name: "李工" }, access: { actions: ["workspaces.create"] } },
  access: { actions: ["training.read"], quota: { gpu_count: 1, concurrent_jobs: 2, storage_gib: 10 } },
};

test("多会话时显示“踢出其他设备”，仅当前会话时不显示", () => {
  const html = renderSpace({ ...spaceCtx, data: { sessions } });
  assert.ok(html.includes('data-action="session-revoke-others"'), "多会话时应有踢出其他设备按钮");
  const single = renderSpace({ ...spaceCtx, data: { sessions: [sessions[0]] } });
  assert.ok(!single.includes('data-action="session-revoke-others"'), "仅当前会话时不应出现该按钮");
});

test("踢出其他设备先弹二次确认：弹窗说明范围与必填勾选，确认后才调接口", async () => {
  const dialog = administrationDialog({ kind: "session-revoke-others-confirm", item: { other_count: 1 } }, ctx);
  assert.equal(dialog.title, "踢出其他设备");
  assert.equal(dialog.submit, "确认踢出");
  assert.ok(dialog.fields.includes("除当前会话外的全部会话立即失效"), "弹窗应说明踢出范围");
  assert.ok(dialog.fields.includes("其他会话") && dialog.fields.includes("1 个"), "弹窗应展示待踢出的其他会话数");
  assert.ok(dialog.fields.includes('name="confirm_revoke" required'));
  const rendered = renderDialog({ kind: "session-revoke-others-confirm", item: { other_count: 1 } }, ctx);
  assert.ok(rendered.includes('role="dialog"') && rendered.includes("确认踢出"));

  const calls = [];
  const api = { async request(path, opts) { calls.push([path, opts?.method]); return { data: { revoked: 1 } }; } };
  const unchecked = new FormData();
  await assert.rejects(saveAdministration(api, { kind: "session-revoke-others-confirm", item: { other_count: 1 } }, unchecked, ctx), /请先勾选确认踢出其他设备/);
  assert.equal(calls.length, 0, "未勾选确认时不应发踢出请求");
  const checked = new FormData(); checked.set("confirm_revoke", "on");
  const result = await saveAdministration(api, { kind: "session-revoke-others-confirm", item: { other_count: 1 } }, checked, ctx);
  assert.deepEqual(calls, [["/auth/sessions/revoke-others", "POST"]]);
  assert.equal(result.toast, "已退出其他 1 个会话");
});

test("点“踢出其他设备”只打开确认弹窗，不直接发踢出请求", async () => {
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
  const button = { dataset: { action: "session-revoke-others", id: "" }, disabled: false, form: null };
  await handlers.click({ target: { closest: () => button } });
  assert.deepEqual(opened, ["session-revoke-others-confirm", { other_count: 1 }]);
  assert.equal(calls.length, 0, "点按钮只应开弹窗，不应直接踢出其他会话");
});
