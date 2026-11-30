// Stage 40-2 宽限期清空/非法值回落后焦点交回宽限期下拉（39-3 残留）：
// 宽限期自定义天数清空分支与非法值回落分支，导航前不再记自定义输入框
// （回落后已隐藏、恢复时按 hidden 丢弃，焦点自然丢失），改为记宽限期
// 下拉，导航后焦点交回下拉；有效值分支仍记自定义输入框、不变。
import test from "node:test";
import assert from "node:assert/strict";
import { restoreFocus } from "../live/focus-restore.js";

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

async function installWithSpies({ path = "/space" } = {}) {
  const handlers = {};
  const navigations = [];
  const toasts = [];
  const selectFocus = [];
  const graceSelect = { dataset: {}, value: "", focus: opts => selectFocus.push(opts) };
  globalThis.document = {
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelector(selector) { return selector === "[data-grace-days-select]" ? graceSelect : null; },
    createElement() { return {}; },
    getElementById() { return null; },
  };
  globalThis.location = { hash: `#${path}` };
  const { installEvents } = await import("../live/events.js");
  const ctx = { ui: {}, path, workspace: { id: "ws1" }, session: { user: { id: "u1" } }, access: { actions: [] }, data: {} };
  installEvents({
    api: { async request() { return { data: {} }; } },
    ctx, load: async () => {}, render: () => {}, persist: () => {},
    navigate: dest => navigations.push(dest), toast: message => toasts.push(message),
    openModal: () => {}, closeModal: () => {},
  });
  return { handlers, navigations, toasts, selectFocus, ctx };
}

const stubTarget = (value, extra) => ({
  matches: selector => selector === "[data-grace-days-custom]",
  dataset: {}, value, selectionStart: null, closest: () => null, form: null, hidden: false, ...extra,
});

const selectEl = focusCalls => ({
  hidden: false, value: "",
  focus: opts => focusCalls.push(opts),
  setSelectionRange: () => { throw new Error("select 不支持选区"); },
});

test("宽限期清空后记宽限期下拉，导航后焦点交回下拉", async () => {
  const { handlers, navigations, toasts, ctx } = await installWithSpies({ path: "/space" });
  handlers.input({ target: stubTarget("") });
  await sleep(350);
  assert.deepEqual(navigations, ["/space?page=1"], "清空后应删 grace_days 参数、按默认 7 天刷新");
  assert.equal(toasts.length, 0, "清空是主动操作，不应提示");
  assert.deepEqual(ctx.ui.focusRestore,
    { selector: "[data-grace-days-select]", cursor: 0, path: "/space" },
    "清空回落后应记宽限期下拉，不再记已隐藏的自定义输入框");
  const focusCalls = [];
  assert.equal(restoreFocus(ctx, { querySelector: () => selectEl(focusCalls) }), true);
  assert.deepEqual(focusCalls, [{ preventScroll: true }], "导航后应聚焦宽限期下拉");
  assert.equal(ctx.ui.focusRestore, null, "恢复后描述符应清除");
});

test("宽限期非法值回落后记宽限期下拉并提示", async () => {
  const { handlers, navigations, toasts, ctx } = await installWithSpies({ path: "/space" });
  handlers.input({ target: stubTarget("999") });
  await sleep(350);
  assert.deepEqual(navigations, ["/space?page=1"], "非法值应提示并回落默认宽限期");
  assert.equal(toasts.length, 1, "非法值应提示一次");
  assert.deepEqual(ctx.ui.focusRestore,
    { selector: "[data-grace-days-select]", cursor: 0, path: "/space" });
});

test("宽限期有效值仍记自定义输入框", async () => {
  const { handlers, navigations, ctx } = await installWithSpies({ path: "/space" });
  handlers.input({ target: stubTarget("14") });
  await sleep(350);
  assert.deepEqual(navigations, ["/space?grace_days=14&page=1"]);
  assert.deepEqual(ctx.ui.focusRestore,
    { selector: "[data-grace-days-custom]", cursor: 2, path: "/space" },
    "有效值分支仍记自定义输入框、不变");
});
