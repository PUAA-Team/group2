// Stage 31-3 存储对账清理失败文件跳过与失败原因记录（28-4 残留）：
// 清理失败清单附异常类型与原因摘要，对账页“上次清理失败”分区展示；
// 确认清理弹窗有上次失败文件时默认勾选跳过，重复清理不再重试，取消
// 勾选则再次尝试；提示里区分本次失败数、跳过数与剩余数。
import test from "node:test";
import assert from "node:assert/strict";
import { renderStorageReconcile } from "../live/pages/admin.js";
import { administrationDialog, saveAdministration } from "../live/administration.js";

const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              params: new URLSearchParams(), q: "", page: 1,
              workspaces: [{ id: "ws_1", name: "研发空间" }], workspace: { id: "ws_1", name: "研发空间" },
              storageReconcile: { workspace_id: "ws_1", orphans: [], missing: [], skipped: [],
                                  orphan_count: 1, missing_count: 0, orphan_size_bytes: 100 },
              data: {} };
const item = { workspace_id: "ws_1", workspace_name: "研发空间", orphan_count: 3,
               orphan_size_bytes: 300, missing_count: 0, batch_limit: 100,
               failed_keys: ["ws_1/artifacts/bad.bin", "ws_1/artifacts/locked.bin"] };

test("有上次失败文件时弹窗默认勾选跳过，无失败文件时不出现跳过选项", () => {
  const dialog = administrationDialog({ kind: "storage-reconcile-confirm", item }, ctx);
  assert.ok(dialog.fields.includes('name="skip_failed"'), "应有跳过失败文件选项");
  assert.ok(dialog.fields.includes('name="skip_failed" checked'), "默认应勾选跳过");
  assert.ok(dialog.fields.includes("跳过上次失败的 2 个文件"), "应说明跳过数量");
  const clean = administrationDialog({ kind: "storage-reconcile-confirm",
    item: { ...item, failed_keys: [] } }, ctx);
  assert.ok(!clean.fields.includes('name="skip_failed"'), "无失败文件时不应出现跳过选项");
});

test("确认提交勾选跳过时传 skip_keys，取消勾选时不传并重试", async () => {
  const calls = [];
  const api = { async request(path, opts) { calls.push([path, opts]); return { data: { deleted_count: 1, failed: [], skipped_failed: [{ storage_key: item.failed_keys[0] }, { storage_key: item.failed_keys[1] }], remaining_orphan_count: 2 } }; } };
  const checked = new FormData();
  checked.set("confirm_reconcile", "on"); checked.set("batch_limit", "100"); checked.set("skip_failed", "on");
  await saveAdministration(api, { kind: "storage-reconcile-confirm", item }, checked, ctx);
  assert.deepEqual(calls[0][1].body, { dry_run: false, limit: 100, skip_keys: item.failed_keys });
  const unchecked = new FormData();
  unchecked.set("confirm_reconcile", "on"); unchecked.set("batch_limit", "100");
  await saveAdministration(api, { kind: "storage-reconcile-confirm", item }, unchecked, ctx);
  assert.deepEqual(calls[1][1].body, { dry_run: false, limit: 100 });
});

test("清理提示区分本次失败、跳过与剩余数，清理结果存入 ctx 供对账页展示", async () => {
  const api = { async request() { return { data: { deleted_count: 1, failed: [{ storage_key: "ws_1/artifacts/bad.bin", error_type: "PermissionError", reason: "拒绝访问" }], skipped_failed: [{ storage_key: "ws_1/artifacts/locked.bin" }], remaining_orphan_count: 2 } }; } };
  const form = new FormData();
  form.set("confirm_reconcile", "on"); form.set("batch_limit", "100"); form.set("skip_failed", "on");
  const result = await saveAdministration(api, { kind: "storage-reconcile-confirm", item }, form, ctx);
  assert.equal(result.toast, "已清理 1 个孤儿文件，1 个失败（原因见下方），跳过 1 个上次失败文件，还剩 2 个");
  assert.equal(ctx.storageFailed.workspace_id, "ws_1");
  assert.equal(ctx.storageFailed.failed[0].error_type, "PermissionError");
  assert.equal(ctx.storageFailed.skipped_failed.length, 1);
});

test("对账页展示上次清理失败原因与跳过说明，失败原因含标记时转义", () => {
  const html = renderStorageReconcile({ ...ctx,
    storageFailed: { workspace_id: "ws_1",
      failed: [{ storage_key: "ws_1/artifacts/bad.bin", error_type: "PermissionError", reason: "<script>alert(1)</script>" }],
      skipped_failed: [{ storage_key: "ws_1/artifacts/locked.bin" }] } });
  assert.ok(html.includes("上次清理失败"), "应有失败分区标题");
  assert.ok(html.includes("PermissionError"), "应展示异常类型");
  assert.ok(html.includes("&lt;script&gt;"), "失败原因里的标记应转义");
  assert.ok(!html.includes("<script>alert(1)</script>"), "不应输出未转义标记");
  assert.ok(html.includes("已跳过上次失败的 1 个文件"), "应说明跳过数");
});

test("对账页失败分区只认同一空间的上次结果，无失败时不显示", () => {
  const other = renderStorageReconcile({ ...ctx,
    storageFailed: { workspace_id: "ws_2", failed: [{ storage_key: "x", error_type: "OSError", reason: "y" }], skipped_failed: [] } });
  assert.ok(!other.includes("上次清理失败"), "换空间后不应显示别空间的失败");
  const empty = renderStorageReconcile({ ...ctx, storageFailed: { workspace_id: "ws_1", failed: [], skipped_failed: [] } });
  assert.ok(!empty.includes("上次清理失败"), "无失败时不应显示失败分区");
});
