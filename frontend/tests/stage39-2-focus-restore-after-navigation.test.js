// Stage 39-2 防抖筛选输入框导航后保持焦点（31-4/32-2/32-4 残留）：三处走
// input 事件 300ms 防抖 + URL 导航的输入框，导航触发 load()/render() 重建
// DOM，输入框被销毁后焦点丢失；导航前把目标选择器与光标位置记在
// ctx.ui.focusRestore 上，重建后按同一口径恢复焦点与光标；批大小自定义
// 输入框本身不导航，非法值隐藏输入框时焦点回到批大小下拉。
import test from "node:test";
import assert from "node:assert/strict";
import { restoreFocus } from "../live/focus-restore.js";

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

async function installWithSpies({ path = "/admin/sessions" } = {}) {
  const handlers = {};
  const navigations = [];
  const selectFocus = [];
  const select = { dataset: { orphanCount: "250" }, value: "custom", focus: opts => selectFocus.push(opts) };
  const graceSelect = { dataset: {}, value: "", focus: opts => selectFocus.push(opts) };
  globalThis.document = {
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelector(selector) {
      if (selector === "[data-batch-limit]") return select;
      if (selector === "[data-grace-days-select]") return graceSelect;
      return null;
    },
    createElement() { return {}; },
    getElementById() { return null; },
  };
  globalThis.location = { hash: `#${path}` };
  const { installEvents } = await import("../live/events.js");
  const ctx = { ui: {}, path, workspace: { id: "ws1" }, session: { user: { id: "u1" } }, access: { actions: [] }, data: {} };
  installEvents({
    api: { async request() { return { data: {} }; } },
    ctx, load: async () => {}, render: () => {}, persist: () => {},
    navigate: dest => navigations.push(dest), toast: () => {}, openModal: () => {}, closeModal: () => {},
  });
  return { handlers, navigations, selectFocus, select, ctx };
}

const stubTarget = (matchesSelector, extra) => ({
  matches: selector => selector === matchesSelector,
  dataset: {}, value: "", selectionStart: null, closest: () => null, form: null, hidden: false, ...extra,
});

test("会话页用户搜索框导航后恢复焦点与光标位置", async () => {
  const { handlers, navigations, ctx } = await installWithSpies({ path: "/admin/sessions" });
  handlers.input({ target: stubTarget("[data-live-filter]", { dataset: { liveFilter: "user_q" }, value: "me", selectionStart: 1 }) });
  await sleep(350);
  assert.deepEqual(navigations, ["/admin/sessions?user_q=me&page=1"], "防抖后应按最后一次输入发一次搜索");
  assert.deepEqual(ctx.ui.focusRestore,
    { selector: '[data-live-filter="user_q"]', cursor: 1, path: "/admin/sessions" }, "导航前应记下目标选择器与光标位置");
  // 重建后恢复：光标回到输入中途的位置（第 1 个字符后）。
  const focusCalls = [], selections = [];
  const el = { hidden: false, value: "me", focus: opts => focusCalls.push(opts), setSelectionRange: (a, b) => selections.push([a, b]) };
  assert.equal(restoreFocus(ctx, { querySelector: selector => selector === '[data-live-filter="user_q"]' ? el : null }), true);
  assert.deepEqual(focusCalls, [{ preventScroll: true }]);
  assert.deepEqual(selections, [[1, 1]]);
  assert.equal(ctx.ui.focusRestore, null, "恢复后描述符应清除，不重复抢焦点");
});

test("宽限期自定义天数输入框导航后恢复焦点；非法值回落时隐藏输入框不恢复", async () => {
  const { handlers, navigations, ctx } = await installWithSpies({ path: "/space" });
  handlers.input({ target: stubTarget("[data-grace-days-custom]", { value: "14" }) });
  await sleep(350);
  assert.deepEqual(navigations, ["/space?grace_days=14&page=1"]);
  // type=number 取不到 selectionStart，按值长回落到末尾。
  assert.deepEqual(ctx.ui.focusRestore, { selector: "[data-grace-days-custom]", cursor: 2, path: "/space" });
  // 有效值重建后输入框可见：只恢复焦点，number 输入框不支持选区。
  const focusCalls = [];
  const el = { hidden: false, value: "14", focus: opts => focusCalls.push(opts),
    setSelectionRange: () => { throw new Error("number 输入框不支持选区"); } };
  assert.equal(restoreFocus(ctx, { querySelector: () => el }), true);
  assert.equal(focusCalls.length, 1, "number 输入框应只恢复焦点，不因选区抛错而失败");
  // 非法值同样导航并记下目标，但回落默认后输入框已隐藏，不恢复焦点。
  handlers.input({ target: stubTarget("[data-grace-days-custom]", { value: "999" }) });
  await sleep(350);
  assert.deepEqual(navigations[1], "/space?page=1", "非法值应提示并回落默认宽限期");
  // stage 40-2：非法值回落后焦点交回宽限期下拉，不再记已隐藏的自定义输入框。
  assert.deepEqual(ctx.ui.focusRestore,
    { selector: "[data-grace-days-select]", cursor: 0, path: "/space" });
  const graceSelect = { hidden: false, value: "", focus: opts => focusCalls.push(opts),
    setSelectionRange: () => { throw new Error("select 不支持选区"); } };
  assert.equal(restoreFocus(ctx, { querySelector: () => graceSelect }), true);
  assert.equal(focusCalls.length, 2, "非法值回落后应聚焦宽限期下拉");
  // 恢复函数本身仍不聚焦隐藏输入框（直接设描述符单测）。
  ctx.ui.focusRestore = { selector: "[data-grace-days-custom]", cursor: 0, path: "/space" };
  const hiddenEl = { hidden: true, value: "", focus: () => { throw new Error("不应聚焦隐藏输入框"); } };
  assert.equal(restoreFocus(ctx, { querySelector: () => hiddenEl }), false);
  assert.equal(ctx.ui.focusRestore, null, "隐藏输入框不恢复焦点，描述符应丢弃");
});

test("清理批大小自定义输入框不导航；非法值时焦点回到批大小下拉", async () => {
  const { handlers, navigations, selectFocus, select, ctx } = await installWithSpies({ path: "/admin/storage" });
  const target = stubTarget("[data-batch-limit-custom]", { value: "200" });
  handlers.input({ target });
  await sleep(350);
  assert.equal(navigations.length, 0, "批大小自定义输入只更新分批提示，不导航、不丢焦点");
  assert.equal(ctx.ui.focusRestore, undefined, "不导航时不应记焦点恢复");
  assert.equal(selectFocus.length, 0, "有效值不应动焦点");
  // 非法值隐藏输入框：焦点回到批大小下拉，不留在已隐藏的输入框上。
  const bad = stubTarget("[data-batch-limit-custom]", { value: "0" });
  handlers.input({ target: bad });
  await sleep(350);
  assert.equal(navigations.length, 0, "非法值同样不导航");
  assert.equal(select.value, "100", "非法值应回落默认批大小 100");
  assert.equal(bad.hidden, true, "非法值应隐藏自定义输入框");
  assert.deepEqual(selectFocus, [{ preventScroll: true }], "焦点应回到批大小下拉");
  // 加载态尚无元素时描述符保留，等数据渲染后再恢复；换页后丢弃。
  ctx.ui.focusRestore = { selector: '[data-live-filter="user_q"]', cursor: 1, path: "/admin/storage" };
  assert.equal(restoreFocus(ctx, { querySelector: () => null }), false);
  assert.ok(ctx.ui.focusRestore, "加载态尚无元素时描述符应保留");
  ctx.path = "/home";
  assert.equal(restoreFocus(ctx, { querySelector: () => null }), false);
  assert.equal(ctx.ui.focusRestore, null, "换页后描述符应丢弃，不跨页抢焦点");
});
