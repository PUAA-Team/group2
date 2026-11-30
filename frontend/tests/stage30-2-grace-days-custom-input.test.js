// Stage 30-2 宽限期选择器支持任意天数输入（29-1 残留）：两处邀请列表
// 的宽限期选择器在三档预设之外增加“自定义天数”输入（0–365 的整数，
// 非法值回落默认 7 天并提示），非预设值（如 14 天）可在选择器上直接
// 显示与回显，不再只能手动改 URL 参数。
import test from "node:test";
import assert from "node:assert/strict";
import { renderUsers } from "../live/pages/admin.js";
import { renderSpace } from "../live/pages/overview.js";
import { graceDaysCustomValue, graceDaysFilter, graceDaysSelected } from "../live/components.js";

const workspace = { id: "w1", name: "研发组", owner_id: "u1" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "",
  session: { user: { id: "u1", display_name: "管理", account: "admin", is_admin: true },
    access: { actions: ["services.write", "members.manage", "training.read", "training.write", "resources.manage", "assistants.use", "datasets.read", "models.read"], quota: {}, role: "admin" } },
  access: { actions: ["services.write", "members.manage", "training.read", "training.write", "resources.manage", "assistants.use", "datasets.read", "models.read"], quota: {}, role: "admin" },
  templates: [], data: {} };
const pagination = { total: 0, page: 1, page_size: 20 };

test("graceDaysSelected：非预设有效值选中自定义，预设与默认不变", () => {
  assert.equal(graceDaysSelected(0, "30"), "0");
  assert.equal(graceDaysSelected(30, "0"), "30");
  assert.equal(graceDaysSelected(7, "0"), "");
  assert.equal(graceDaysSelected(undefined, "30"), "30");
  assert.equal(graceDaysSelected(null, ""), "");
  assert.equal(graceDaysSelected("30", "0"), "0");
  assert.equal(graceDaysSelected(14, "30"), "custom");
  assert.equal(graceDaysSelected(14, ""), "custom");
  assert.equal(graceDaysSelected(undefined, "14"), "custom");
  assert.equal(graceDaysSelected(365, ""), "custom");
  assert.equal(graceDaysSelected(366, ""), "");
  assert.equal(graceDaysSelected(-1, ""), "");
});

test("graceDaysCustomValue：仅非预设有效值返回天数，其余为空", () => {
  assert.equal(graceDaysCustomValue(14, "30"), "14");
  assert.equal(graceDaysCustomValue(undefined, "14"), "14");
  assert.equal(graceDaysCustomValue(0, ""), "");
  assert.equal(graceDaysCustomValue(7, ""), "");
  assert.equal(graceDaysCustomValue(30, ""), "");
  assert.equal(graceDaysCustomValue(null, ""), "");
  assert.equal(graceDaysCustomValue(400, ""), "");
});

test("graceDaysFilter：默认与预设时自定义输入隐藏，非预设值时显示并回显", () => {
  const fallback = graceDaysFilter(undefined, "");
  assert.ok(fallback.includes('<option value="" selected'), "未传值时应选中默认 7 天");
  assert.ok(fallback.includes('<option value="custom"'), "应有自定义天数选项");
  assert.ok(fallback.includes('data-grace-days-custom'), "应有自定义天数输入框");
  assert.ok(/data-grace-days-custom[^>]*hidden/.test(fallback), "默认时自定义输入框应隐藏");
  const preset = graceDaysFilter(30, "");
  assert.ok(preset.includes('<option value="30" selected'), "30 天预设应选中");
  assert.ok(/data-grace-days-custom[^>]*hidden/.test(preset), "预设时自定义输入框应隐藏");
  const custom = graceDaysFilter(14, "");
  assert.ok(custom.includes('<option value="custom" selected'), "14 天应选中自定义天数");
  assert.ok(custom.includes('value="14"'), "自定义输入框应回显 14 天");
  assert.ok(!/data-grace-days-custom[^>]*hidden/.test(custom), "自定义值时输入框应显示");
});

test("用户管理页：接口返回 14 天时选中自定义并回显输入框", () => {
  const invitations = [
    { id: "inv_1", workspace_name: "研发组", role: "editor", status: "expired_grace", used_by_account: null, expires_at: "2026-11-25T00:00:00Z" },
  ];
  const ctx = { ...base, tab: "users", groups: [], invitations, invitationsGraceDays: 14,
    params: new URLSearchParams("grace_days=30"), data: { data: [], pagination } };
  const html = renderUsers(ctx);
  assert.ok(html.includes('<option value="custom" selected'), "接口返回 14 天时应选中自定义天数");
  assert.ok(html.includes('value="14"'), "自定义输入框应回显 14 天");
  const preset = renderUsers({ ...ctx, invitationsGraceDays: 30, params: new URLSearchParams() });
  assert.ok(preset.includes('<option value="30" selected'), "接口返回 30 天时仍选中预设");
});

test("用户空间页：接口返回 14 天时选中自定义并回显输入框", () => {
  const invites = [
    { id: "win_1", code_preview: "aaaa1111…", role: "editor", require_approval: false, max_uses: null, used_count: 0, expires_at: "2026-11-25T00:00:00Z", revoked_at: null, status: "expired_grace" },
  ];
  const ctx = { ...base, path: "/space", invitesGraceDays: 14,
    params: new URLSearchParams("grace_days=0"),
    data: { members: { data: [], pagination }, invites, joinRequests: [] } };
  const html = renderSpace(ctx);
  assert.ok(html.includes('<option value="custom" selected'), "接口返回 14 天时应选中自定义天数");
  assert.ok(html.includes('value="14"'), "自定义输入框应回显 14 天");
});

test("宽限期选择器 change 联动：选自定义只展开输入框，预设与输入值写 URL，非法值回落默认并提示", async () => {
  const handlers = {};
  const customInput = { hidden: true, focused: false, focus() { this.focused = true; } };
  globalThis.document = {
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelector(selector) { return selector === "[data-grace-days-custom]" ? customInput : null; },
    createElement() { return {}; },
    getElementById() { return null; },
  };
  globalThis.location = { hash: "#/admin/users" };
  const navigations = [];
  const toasts = [];
  const { installEvents } = await import("../live/events.js");
  installEvents({
    api: { async request() { return { data: {} }; } },
    ctx: { ui: {}, workspace: { id: "ws1" }, session: { user: { id: "u1" } }, access: { actions: [] }, data: {} },
    load: async () => {}, render: () => {}, persist: () => {},
    navigate: target => navigations.push(target), toast: message => toasts.push(message),
    openModal: () => {}, closeModal: () => {},
  });
  const target = (selector, value) => ({
    matches: wanted => wanted === selector,
    value, dataset: {}, closest: () => null, form: null,
  });
  handlers.change({ target: target("[data-grace-days-select]", "custom") });
  assert.equal(customInput.hidden, false, "选自定义天数时应展开输入框");
  assert.equal(customInput.focused, true, "展开输入框时应聚焦");
  assert.equal(navigations.length, 0, "选自定义时不应改 URL 刷新");
  handlers.change({ target: target("[data-grace-days-select]", "30") });
  assert.equal(customInput.hidden, true, "改选预设时应隐藏输入框");
  assert.equal(navigations.at(-1), "/admin/users?grace_days=30&page=1", "改选预设应写 URL 刷新");
  handlers.change({ target: target("[data-grace-days-custom]", "14") });
  assert.equal(navigations.at(-1), "/admin/users?grace_days=14&page=1", "输入 14 天应写 URL 刷新");
  handlers.change({ target: target("[data-grace-days-custom]", "400") });
  assert.equal(toasts.at(-1), "请输入 0–365 的整数天数，已恢复默认宽限期（7 天）", "超范围值应提示");
  assert.equal(navigations.at(-1), "/admin/users?page=1", "超范围值应回落默认 7 天（删 URL 参数）");
  handlers.change({ target: target("[data-grace-days-custom]", "12.5") });
  assert.equal(toasts.at(-1), "请输入 0–365 的整数天数，已恢复默认宽限期（7 天）", "非整数值应提示");
  assert.equal(navigations.at(-1), "/admin/users?page=1", "非整数值应回落默认 7 天");
});
