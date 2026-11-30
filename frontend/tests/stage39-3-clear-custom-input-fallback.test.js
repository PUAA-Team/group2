// Stage 39-3 宽限期/批大小自定义输入框清空后回落默认值（32-2/32-4
// 残留）：清空自定义输入框不再停在空值按旧值展示——宽限期写回默认 7 天
// （删 grace_days 参数）并刷新列表，批大小写回默认 100（下拉选回 100、
// 输入框清空隐藏、提示按 100 更新、焦点交回下拉）；清空是主动操作，不提示。
import test from "node:test";
import assert from "node:assert/strict";

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

async function installWithSpies(orphanCount = "250") {
  const handlers = {};
  const navigations = [];
  const toasts = [];
  const notice = { hidden: false, textContent: "" };
  const select = { value: "custom", dataset: { orphanCount }, focused: false,
    focus() { this.focused = true; } };
  const customInput = { hidden: false, value: "", focused: false, focus() { this.focused = true; },
    matches: selector => selector === "[data-batch-limit-custom]",
    dataset: {}, closest: () => null, form: null };
  globalThis.document = {
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelector(selector) {
      if (selector === "[data-batch-notice]") return notice;
      if (selector === "[data-batch-limit]") return select;
      if (selector === "[data-batch-limit-custom]") return customInput;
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
  return { handlers, navigations, toasts, notice, select, customInput };
}

const graceTarget = value => ({
  matches: selector => selector === "[data-grace-days-custom]",
  value, dataset: {}, closest: () => null, form: null,
});

test("宽限期：清空自定义输入框写回默认 7 天并刷新列表，连续清空只导航一次", async () => {
  const { handlers, navigations, toasts } = await installWithSpies();
  handlers.input({ target: graceTarget("") });
  await sleep(100);
  handlers.input({ target: graceTarget("") });
  await sleep(100);
  assert.equal(navigations.length, 0, "防抖期内不应导航");
  await sleep(300);
  assert.deepEqual(navigations, ["/admin/users?page=1"], "清空后应删 grace_days 参数、按默认 7 天刷新，且只导航一次");
  assert.equal(toasts.length, 0, "清空是主动操作，不应提示");
});

test("批大小：清空自定义输入框写回默认 100，提示按 100 更新，焦点交回下拉", async () => {
  const { handlers, toasts, notice, select, customInput } = await installWithSpies();
  customInput.value = "";
  handlers.input({ target: customInput });
  await sleep(350);
  assert.equal(toasts.length, 0, "清空是主动操作，不应提示");
  assert.equal(select.value, "100", "清空后下拉应选回默认 100");
  assert.equal(select.focused, true, "清空后焦点应交回批大小下拉");
  assert.equal(customInput.value, "", "清空后自定义输入框应为空");
  assert.equal(customInput.hidden, true, "清空后自定义输入框应隐藏");
  assert.equal(notice.hidden, false, "250 个孤儿、批大小 100 时提示应显示");
  assert.equal(notice.textContent, "孤儿文件较多，本次最多清理前 100 个，清理后可继续下一批。", "清空后提示应按默认 100 报数");
});

test("批大小：清空后孤儿数不超过 100 时提示隐藏；宽限期有效值输入仍按原口径写 URL", async () => {
  const { handlers, navigations, notice, select, customInput } = await installWithSpies("80");
  customInput.value = "";
  handlers.input({ target: customInput });
  await sleep(350);
  assert.equal(select.value, "100", "清空后下拉仍应选回默认 100");
  assert.equal(notice.hidden, true, "80 个孤儿、批大小 100 时提示应隐藏");
  handlers.input({ target: graceTarget("14") });
  await sleep(350);
  assert.deepEqual(navigations, ["/admin/users?grace_days=14&page=1"], "有效值输入仍按原口径写 URL");
});
