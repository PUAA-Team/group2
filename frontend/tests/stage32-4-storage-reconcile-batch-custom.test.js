// Stage 32-4 清理批大小支持任意数值输入（29-4 残留）：确认清理弹窗
// 的批大小选择在三档预设（50/100/200）之外增加“自定义数量”输入
// （1–1000 的整数，后端 limit 上限），非法值提示并回落默认 100；
// 自定义值在选择器上直接显示与回显，不再只能调后端接口传 limit。
import test from "node:test";
import assert from "node:assert/strict";
import { administrationDialog, saveAdministration } from "../live/administration.js";
import { batchLimitCustomValue, batchLimitField, batchLimitSelected } from "../live/components.js";

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              params: new URLSearchParams(), q: "", page: 1, workspaces: [], data: {} };
const item = { workspace_id: "ws_1", workspace_name: "研发空间", orphan_count: 250,
               orphan_size_bytes: 2500, missing_count: 0, batch_limit: 100 };

test("batchLimitSelected：预设选中对应档，非预设有效值选中自定义，缺失/非法回落 100", () => {
  assert.equal(batchLimitSelected(50), "50");
  assert.equal(batchLimitSelected(100), "100");
  assert.equal(batchLimitSelected(200), "200");
  assert.equal(batchLimitSelected(150), "custom");
  assert.equal(batchLimitSelected(1), "custom");
  assert.equal(batchLimitSelected(1000), "custom");
  assert.equal(batchLimitSelected(undefined), "100");
  assert.equal(batchLimitSelected(null), "100");
  assert.equal(batchLimitSelected("150"), "custom");
  assert.equal(batchLimitSelected(0), "100");
  assert.equal(batchLimitSelected(1001), "100");
  assert.equal(batchLimitSelected("abc"), "100");
});

test("batchLimitCustomValue：仅非预设有效值返回数量，其余为空", () => {
  assert.equal(batchLimitCustomValue(150), "150");
  assert.equal(batchLimitCustomValue("150"), "150");
  assert.equal(batchLimitCustomValue(50), "");
  assert.equal(batchLimitCustomValue(100), "");
  assert.equal(batchLimitCustomValue(200), "");
  assert.equal(batchLimitCustomValue(undefined), "");
  assert.equal(batchLimitCustomValue(0), "");
  assert.equal(batchLimitCustomValue(1001), "");
});

test("batchLimitField：默认选中 100 且自定义输入隐藏，非预设值时选中自定义并回显", () => {
  const fallback = batchLimitField(100, 250);
  assert.ok(fallback.includes('name="batch_limit"'), "应有批大小选择框");
  assert.ok(fallback.includes('data-batch-limit'), "选择框应带联动标记");
  assert.ok(fallback.includes('data-orphan-count="250"'), "选择框应带孤儿总数供联动判断");
  assert.ok(fallback.includes('<option value="custom"'), "应有自定义数量选项");
  assert.ok(fallback.includes('data-batch-limit-custom'), "应有自定义数量输入框");
  assert.ok(fallback.includes('name="batch_limit_custom"'), "自定义输入应随表单提交");
  assert.ok(/data-batch-limit-custom[^>]*hidden/.test(fallback), "默认时自定义输入框应隐藏");
  const custom = batchLimitField(150, 250);
  assert.ok(custom.includes('<option value="custom" selected'), "150 应选中自定义数量");
  assert.ok(custom.includes('value="150"'), "自定义输入框应回显 150");
  assert.ok(!/data-batch-limit-custom[^>]*hidden/.test(custom), "自定义值时输入框应显示");
});

test("确认清理弹窗：批大小 150 时选中自定义并回显，提示按 150 报数", () => {
  const dialog = administrationDialog({ kind: "storage-reconcile-confirm",
    item: { ...item, batch_limit: 150 } }, ctx);
  assert.ok(dialog.fields.includes('<option value="custom" selected'), "150 应选中自定义数量");
  assert.ok(dialog.fields.includes('value="150"'), "自定义输入框应回显 150");
  assert.ok(dialog.fields.includes("本次最多清理前 150 个，清理后可继续下一批"));
});

test("确认提交按自定义批大小传 limit：150 带 limit 150，非法与缺省回落 100", async () => {
  const calls = [];
  const api = { async request(path, opts) { calls.push([path, opts]); return { data: { deleted_count: 150, failed: [], remaining_orphan_count: 100 } }; } };
  const custom = new FormData();
  custom.set("confirm_reconcile", "on"); custom.set("batch_limit", "custom"); custom.set("batch_limit_custom", "150");
  const result = await saveAdministration(api, { kind: "storage-reconcile-confirm", item }, custom, ctx);
  assert.deepEqual(calls[0][1].body, { dry_run: false, limit: 150 });
  assert.equal(result.toast, "已清理 150 个孤儿文件，还剩 100 个", "提示应按实际批大小报数");
  for (const bad of ["0", "1001", "12.5", "abc", ""]) {
    const form = new FormData();
    form.set("confirm_reconcile", "on"); form.set("batch_limit", "custom"); form.set("batch_limit_custom", bad);
    await saveAdministration(api, { kind: "storage-reconcile-confirm", item }, form, ctx);
    assert.deepEqual(calls.at(-1)[1].body, { dry_run: false, limit: 100 }, `自定义值 ${JSON.stringify(bad)} 应回落 100`);
  }
  const missing = new FormData();
  missing.set("confirm_reconcile", "on"); missing.set("batch_limit", "custom");
  await saveAdministration(api, { kind: "storage-reconcile-confirm", item }, missing, ctx);
  assert.deepEqual(calls.at(-1)[1].body, { dry_run: false, limit: 100 }, "选自定义但未填数量时应回落 100");
});

async function installWithSpies() {
  const handlers = {};
  const toasts = [];
  const notice = { hidden: false, textContent: "" };
  const select = { value: "100", dataset: { orphanCount: "250" } };
  const customInput = { hidden: true, value: "", focused: false, focus() { this.focused = true; },
    // 自定义输入框本身就是事件 target（与真实 DOM 一致）：防抖回调读到的
    // target.value 是触发时刻的最新值，非法回落时对 target 的清空也落到它身上。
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
  const { installEvents } = await import("../live/events.js");
  installEvents({
    api: { async request() { return { data: {} }; } },
    ctx: { ui: {}, workspace: { id: "ws1" }, session: { user: { id: "u1" } }, access: { actions: [] }, data: {} },
    load: async () => {}, render: () => {}, persist: () => {},
    navigate: () => {}, toast: message => toasts.push(message),
    openModal: () => {}, closeModal: () => {},
  });
  return { handlers, toasts, notice, select, customInput };
}

const selectTarget = value => ({
  matches: selector => selector === "[data-batch-limit]",
  value, dataset: { orphanCount: "250" }, closest: () => null, form: null,
});

test("批大小选择器 change 联动：选自定义只展开输入框，改选预设隐藏输入框并更新提示", async () => {
  const { handlers, notice, customInput } = await installWithSpies();
  handlers.change({ target: selectTarget("custom") });
  assert.equal(customInput.hidden, false, "选自定义数量时应展开输入框");
  assert.equal(customInput.focused, true, "展开输入框时应聚焦");
  assert.equal(notice.textContent, "", "选自定义时不应改提示");
  handlers.change({ target: selectTarget("200") });
  assert.equal(customInput.hidden, true, "改选预设时应隐藏输入框");
  assert.equal(notice.hidden, false, "250 个孤儿改选 200 仍超批大小，提示应显示");
  assert.equal(notice.textContent, "孤儿文件较多，本次最多清理前 200 个，清理后可继续下一批。");
  handlers.change({ target: selectTarget("50") });
  assert.equal(notice.textContent, "孤儿文件较多，本次最多清理前 50 个，清理后可继续下一批。");
});

test("自定义数量输入 300ms 防抖更新提示，连续输入只按最后一次算", async () => {
  const { handlers, notice, customInput } = await installWithSpies();
  customInput.value = "1";
  handlers.input({ target: customInput });
  await sleep(100);
  customInput.value = "150";
  handlers.input({ target: customInput });
  await sleep(100);
  assert.equal(notice.textContent, "", "防抖期内不应更新提示");
  await sleep(300);
  assert.equal(notice.hidden, false, "250 个孤儿、批大小 150 时提示应显示");
  assert.equal(notice.textContent, "孤儿文件较多，本次最多清理前 150 个，清理后可继续下一批。");
  customInput.value = "300";
  handlers.input({ target: customInput });
  await sleep(350);
  assert.equal(notice.hidden, true, "250 个孤儿、批大小 300 时提示应隐藏");
});

test("自定义数量非法值提示并回落默认 100，清空输入同样回落默认 100（stage 39-3）", async () => {
  const { handlers, toasts, notice, select, customInput } = await installWithSpies();
  customInput.hidden = false; customInput.value = "1001"; select.value = "custom";
  handlers.input({ target: customInput });
  await sleep(350);
  assert.equal(toasts.at(-1), "请输入 1–1000 的整数批大小，已恢复默认批大小（100 个）", "超范围值应提示");
  assert.equal(select.value, "100", "非法值应把下拉选回 100");
  assert.equal(customInput.value, "", "非法值应清空自定义输入");
  assert.equal(customInput.hidden, true, "非法值应隐藏自定义输入框");
  assert.equal(notice.textContent, "孤儿文件较多，本次最多清理前 100 个，清理后可继续下一批。");
  customInput.hidden = false; customInput.value = "12.5"; select.value = "custom";
  handlers.input({ target: customInput });
  await sleep(350);
  assert.equal(toasts.at(-1), "请输入 1–1000 的整数批大小，已恢复默认批大小（100 个）", "非整数值应提示");
  const before = toasts.length;
  customInput.hidden = false; customInput.value = ""; select.value = "custom";
  handlers.input({ target: customInput });
  await sleep(350);
  assert.equal(toasts.length, before, "清空是主动操作，不应提示");
  assert.equal(select.value, "100", "清空输入应把下拉选回默认 100");
  assert.equal(customInput.value, "", "清空输入后自定义输入框应为空");
  assert.equal(customInput.hidden, true, "清空输入后自定义输入框应隐藏");
  assert.equal(notice.hidden, false, "250 个孤儿、批大小 100 时提示应显示");
  assert.equal(notice.textContent, "孤儿文件较多，本次最多清理前 100 个，清理后可继续下一批。", "清空输入后提示应按默认 100 报数");
});
