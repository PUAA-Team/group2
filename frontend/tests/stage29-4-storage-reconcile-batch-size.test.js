// Stage 29-4 存储对账清理批次可配批大小（28-4 残留）：确认清理弹窗
// 增加批大小选择（50/100/200，默认 100），确认提交按所选值传 limit，
// 分批提示随所选批大小联动更新，提示按实际批大小报清理数与剩余数。
import test from "node:test";
import assert from "node:assert/strict";
import { administrationDialog, saveAdministration } from "../live/administration.js";

const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              params: new URLSearchParams(), q: "", page: 1, workspaces: [], data: {} };
const item = { workspace_id: "ws_1", workspace_name: "研发空间", orphan_count: 250,
               orphan_size_bytes: 2500, missing_count: 0, batch_limit: 100 };

test("确认清理弹窗有批大小选择：50/100/200，默认选中 100", () => {
  const dialog = administrationDialog({ kind: "storage-reconcile-confirm", item }, ctx);
  assert.ok(dialog.fields.includes('name="batch_limit"'), "应有批大小选择框");
  assert.ok(dialog.fields.includes('data-batch-limit'), "选择框应带联动标记");
  assert.ok(dialog.fields.includes('data-orphan-count="250"'), "选择框应带孤儿总数供联动判断");
  assert.ok(dialog.fields.includes('<option value="50" >50 个</option>'));
  assert.ok(dialog.fields.includes('<option value="100" selected>100 个</option>'), "默认应选中 100");
  assert.ok(dialog.fields.includes('<option value="200" >200 个</option>'));
});

test("分批提示在孤儿超默认批大小时显示，孤儿不多时隐藏", () => {
  const dialog = administrationDialog({ kind: "storage-reconcile-confirm", item }, ctx);
  assert.ok(dialog.fields.includes("本次最多清理前 100 个，清理后可继续下一批"));
  assert.ok(!dialog.fields.includes("data-batch-notice hidden"), "250 个孤儿超 100 时提示应显示");
  const small = administrationDialog({ kind: "storage-reconcile-confirm",
    item: { ...item, orphan_count: 2 } }, ctx);
  assert.ok(small.fields.includes("data-batch-notice hidden"), "2 个孤儿不超批大小时提示应隐藏");
});

test("确认提交按所选批大小传 limit：改选 200 带 limit 200，缺省与非法值回落 100", async () => {
  const calls = [];
  const api = { async request(path, opts) { calls.push([path, opts]); return { data: { deleted_count: 200, failed: [], remaining_orphan_count: 50 } }; } };
  const checked200 = new FormData();
  checked200.set("confirm_reconcile", "on"); checked200.set("batch_limit", "200");
  const result = await saveAdministration(api, { kind: "storage-reconcile-confirm", item }, checked200, ctx);
  assert.deepEqual(calls[0][1].body, { dry_run: false, limit: 200 });
  assert.equal(result.toast, "已清理 200 个孤儿文件，还剩 50 个", "提示应按实际批大小报数");
  const fallback = new FormData(); fallback.set("confirm_reconcile", "on");
  await saveAdministration(api, { kind: "storage-reconcile-confirm", item }, fallback, ctx);
  assert.deepEqual(calls[1][1].body, { dry_run: false, limit: 100 });
  const illegal = new FormData();
  illegal.set("confirm_reconcile", "on"); illegal.set("batch_limit", "999");
  await saveAdministration(api, { kind: "storage-reconcile-confirm", item }, illegal, ctx);
  assert.deepEqual(calls[2][1].body, { dry_run: false, limit: 100 });
});

test("改选批大小时分批提示联动更新：超批大小改文案，不超则隐藏", async () => {
  const handlers = {};
  const notice = { hidden: false, textContent: "" };
  globalThis.document = {
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelector(selector) { return selector === "[data-batch-notice]" ? notice : null; },
    createElement() { return {}; },
    getElementById() { return null; },
  };
  const { installEvents } = await import("../live/events.js");
  installEvents({
    api: { async request() { return { data: {} }; } },
    ctx: { ui: {}, workspace: { id: "ws1" }, session: { user: { id: "u1" } }, access: { actions: [] }, data: {} },
    load: async () => {}, render: () => {}, persist: () => {},
    navigate: () => {}, toast: () => {}, openModal: () => {}, closeModal: () => {},
  });
  const target = (value, orphanCount) => ({
    matches: selector => selector === "[data-batch-limit]",
    value, dataset: { orphanCount }, closest: () => null, form: null,
  });
  handlers.change({ target: target("200", "250") });
  assert.equal(notice.hidden, false, "250 个孤儿改选 200 仍超批大小，提示应显示");
  assert.equal(notice.textContent, "孤儿文件较多，本次最多清理前 200 个，清理后可继续下一批。");
  handlers.change({ target: target("200", "150") });
  assert.equal(notice.hidden, true, "150 个孤儿改选 200 不再超批大小，提示应隐藏");
  handlers.change({ target: target("50", "150") });
  assert.equal(notice.hidden, false, "150 个孤儿改选 50 又超批大小，提示应重新显示");
  assert.equal(notice.textContent, "孤儿文件较多，本次最多清理前 50 个，清理后可继续下一批。");
});
