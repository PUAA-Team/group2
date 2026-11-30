// Stage 53-4 宽限期/批大小自定义输入框输入过程实时校验（30-2/32-4 残留）：
// 两处自定义输入框目前只在 input 事件 300ms 防抖后校验并写 URL，输入过程
// 中无任何反馈；本轮在输入时即时校验格式（非数字、超范围立即在输入框旁
// 给 inline 提示，不导航、不改 URL、不冲掉输入中的值），防抖后仍按原口
// 径写 URL 或回落默认值；非法值回落与清空回落分支（32-2/39-3）不变。
import test from "node:test";
import assert from "node:assert/strict";

import { batchLimitField } from "../live/components.js";
import { graceDaysFilter } from "../live/components.js";

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

async function installWithSpies() {
  const handlers = {};
  const navigations = [];
  const toasts = [];
  const graceHint = { hidden: true, textContent: "" };
  const batchHint = { hidden: true, textContent: "" };
  const batchNotice = { hidden: false, textContent: "" };
  const batchSelect = { value: "custom", dataset: { orphanCount: "500" }, focus: () => {} };
  globalThis.document = {
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelector(selector) {
      if (selector === "[data-grace-days-hint]") return graceHint;
      if (selector === "[data-batch-limit-hint]") return batchHint;
      if (selector === "[data-batch-notice]") return batchNotice;
      if (selector === "[data-batch-limit]") return batchSelect;
      return null;
    },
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
  return { handlers, navigations, toasts, graceHint, batchHint, batchNotice, batchSelect };
}

const graceTarget = value => ({
  matches: selector => selector === "[data-grace-days-custom]",
  value, dataset: {}, closest: () => null, form: null,
});
const batchTarget = value => ({
  matches: selector => selector === "[data-batch-limit-custom]",
  value, dataset: {}, closest: () => null, form: null,
});
const graceSelectTarget = value => ({
  matches: selector => selector === "[data-grace-days-select]",
  value, dataset: {}, closest: () => null, form: null,
});
const batchSelectTarget = value => ({
  matches: selector => selector === "[data-batch-limit]",
  value, dataset: { orphanCount: "500" }, closest: () => null, form: null,
});

test("宽限期：输入非法值即时给 inline 提示且不导航，防抖后仍按原口径回落默认", async () => {
  const { handlers, navigations, toasts, graceHint } = await installWithSpies();
  handlers.input({ target: graceTarget("400") });
  assert.equal(graceHint.hidden, false, "超范围值应立即显示 inline 提示");
  assert.equal(graceHint.textContent, "请输入 0–365 的整数天数");
  assert.equal(navigations.length, 0, "即时校验不应导航");
  await sleep(100);
  assert.equal(navigations.length, 0, "防抖期内仍不应导航");
  await sleep(300);
  assert.equal(toasts.at(-1), "请输入 0–365 的整数天数，已恢复默认宽限期（7 天）", "防抖后非法值仍按原口径提示并回落");
  assert.equal(navigations.at(-1), "/admin/users?page=1", "防抖后非法值应回落默认 7 天");
});

test("宽限期：输入有效值不显示提示，防抖后仍按原口径写 URL", async () => {
  const { handlers, navigations, graceHint } = await installWithSpies();
  graceHint.hidden = false;
  graceHint.textContent = "请输入 0–365 的整数天数";
  handlers.input({ target: graceTarget("14") });
  assert.equal(graceHint.hidden, true, "有效值应立即隐藏 inline 提示");
  assert.equal(graceHint.textContent, "");
  await sleep(350);
  assert.deepEqual(navigations, ["/admin/users?grace_days=14&page=1"], "防抖后有效值仍按原口径写 URL");
});

test("宽限期：清空输入不显示 inline 提示，防抖后仍按原口径回落默认", async () => {
  const { handlers, navigations, toasts, graceHint } = await installWithSpies();
  graceHint.hidden = false;
  graceHint.textContent = "请输入 0–365 的整数天数";
  handlers.input({ target: graceTarget("") });
  assert.equal(graceHint.hidden, true, "清空输入不应显示 inline 提示");
  await sleep(350);
  assert.deepEqual(navigations, ["/admin/users?page=1"], "清空后仍删参数、按默认 7 天刷新");
  assert.equal(toasts.length, 0, "清空是主动操作，不应提示");
});

test("批大小：输入非法值即时给 inline 提示且不改提示，防抖后仍按原口径回落默认", async () => {
  const { handlers, toasts, batchHint, batchSelect } = await installWithSpies();
  handlers.input({ target: batchTarget("0") });
  assert.equal(batchHint.hidden, false, "超范围值应立即显示 inline 提示");
  assert.equal(batchHint.textContent, "请输入 1–1000 的整数批大小");
  await sleep(100);
  assert.equal(batchHint.hidden, false, "防抖期内提示应仍在");
  await sleep(300);
  assert.equal(toasts.at(-1), "请输入 1–1000 的整数批大小，已恢复默认批大小（100 个）", "防抖后非法值仍按原口径提示并回落");
  assert.equal(batchSelect.value, "100", "防抖后下拉应选回 100");
  assert.equal(batchHint.hidden, true, "回落后输入框已隐藏，提示应一并隐藏");
});

test("批大小：输入有效值不显示提示，防抖后仍按原口径更新分批提示", async () => {
  const { handlers, batchHint, batchNotice } = await installWithSpies();
  batchHint.hidden = false;
  batchHint.textContent = "请输入 1–1000 的整数批大小";
  handlers.input({ target: batchTarget("250") });
  assert.equal(batchHint.hidden, true, "有效值应立即隐藏 inline 提示");
  assert.equal(batchHint.textContent, "");
  await sleep(350);
  assert.equal(batchNotice.hidden, false, "孤儿 500 个超过 250 时提示应显示");
  assert.equal(batchNotice.textContent, "孤儿文件较多，本次最多清理前 250 个，清理后可继续下一批。");
});

test("改选预设时自定义输入框隐藏，inline 提示一并隐藏", async () => {
  const { handlers, graceHint, batchHint } = await installWithSpies();
  graceHint.hidden = false;
  graceHint.textContent = "请输入 0–365 的整数天数";
  batchHint.hidden = false;
  batchHint.textContent = "请输入 1–1000 的整数批大小";
  handlers.change({ target: graceSelectTarget("30") });
  assert.equal(graceHint.hidden, true, "宽限期改选预设时提示应隐藏");
  handlers.change({ target: batchSelectTarget("100") });
  assert.equal(batchHint.hidden, true, "批大小改选预设时提示应隐藏");
});

test("控件渲染：两处自定义输入框旁各有一个默认隐藏的 inline 提示元素", () => {
  const grace = graceDaysFilter(14, "");
  assert.ok(grace.includes('data-grace-days-hint'), "宽限期控件应有 inline 提示元素");
  assert.ok(/data-grace-days-hint[^>]*hidden/.test(grace), "宽限期提示默认应隐藏");
  const batch = batchLimitField(150, 250);
  assert.ok(batch.includes('data-batch-limit-hint'), "批大小控件应有 inline 提示元素");
  assert.ok(/data-batch-limit-hint[^>]*hidden/.test(batch), "批大小提示默认应隐藏");
});
