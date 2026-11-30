// Stage 32-2 宽限期自定义天数输入改实时防抖（30-2/31-4 残留）：自定义
// 天数输入框由 change 事件（回车/失焦触发）改为 input 事件 300ms 防抖
// 实时校验与写 URL，与 31-4 的会话用户搜索框同一模式；非法值提示并
// 回落默认 7 天；change 事件不再处理该输入框，避免重复导航。
import test from "node:test";
import assert from "node:assert/strict";

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

async function installWithSpies() {
  const handlers = {};
  const navigations = [];
  const toasts = [];
  globalThis.document = {
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelector() { return null; },
    createElement() { return {}; },
    getElementById() { return null; },
  };
  globalThis.location = { hash: "#/admin/users" };
  const { installEvents } = await import("../live/events.js");
  installEvents({
    api: { async request() { return { data: {} }; } },
    ctx: { ui: {}, workspace: { id: "ws1" }, session: { user: { id: "u1" } }, access: { actions: [] }, data: {} },
    load: async () => {}, render: () => {}, persist: () => {},
    navigate: target => navigations.push(target), toast: message => toasts.push(message),
    openModal: () => {}, closeModal: () => {},
  });
  return { handlers, navigations, toasts };
}

const customTarget = value => ({
  matches: selector => selector === "[data-grace-days-custom]",
  value, dataset: {}, closest: () => null, form: null,
});

test("输入后 300ms 防抖触发校验与写 URL，连续输入只发一次", async () => {
  const { handlers, navigations } = await installWithSpies();
  handlers.input({ target: customTarget("1") });
  await sleep(100);
  handlers.input({ target: customTarget("14") });
  await sleep(100);
  assert.equal(navigations.length, 0, "防抖期内不应发请求");
  await sleep(300);
  assert.deepEqual(navigations, ["/admin/users?grace_days=14&page=1"], "防抖后只应按最后一次输入发一次");
});

test("非法值提示并回落默认 7 天（删 URL 参数）", async () => {
  const { handlers, navigations, toasts } = await installWithSpies();
  handlers.input({ target: customTarget("400") });
  await sleep(350);
  assert.equal(toasts.at(-1), "请输入 0–365 的整数天数，已恢复默认宽限期（7 天）", "超范围值应提示");
  assert.equal(navigations.at(-1), "/admin/users?page=1", "超范围值应回落默认 7 天");
  handlers.input({ target: customTarget("12.5") });
  await sleep(350);
  assert.equal(toasts.at(-1), "请输入 0–365 的整数天数，已恢复默认宽限期（7 天）", "非整数值应提示");
  assert.equal(navigations.at(-1), "/admin/users?page=1", "非整数值应回落默认 7 天");
});

test("清空输入写回默认 7 天并刷新列表（stage 39-3，不提示）", async () => {
  const { handlers, navigations, toasts } = await installWithSpies();
  handlers.input({ target: customTarget("") });
  await sleep(350);
  assert.deepEqual(navigations, ["/admin/users?page=1"], "清空输入应删 grace_days 参数、按默认 7 天刷新");
  assert.equal(toasts.length, 0, "清空是主动操作，不应提示");
});

test("change 事件不再触发该输入框，不与防抖重复导航", async () => {
  const { handlers, navigations } = await installWithSpies();
  handlers.change({ target: customTarget("14") });
  await sleep(50);
  assert.equal(navigations.length, 0, "回车/失焦的 change 不应再发一次导航");
});
