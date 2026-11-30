// Stage 28-4 存储对账孤儿表分页/分批清理（25-5 残留）：
// 预览按每页 100 条分页展示并可翻页；确认清理每批最多删 100 个，
// 提示如实报剩余数；孤儿超 100 个时弹窗说明分批清理。
import test from "node:test";
import assert from "node:assert/strict";
import { renderStorageReconcile } from "../live/pages/admin.js";
import { administrationDialog, saveAdministration } from "../live/administration.js";

const workspaces = [
  { id: "ws_1", name: "研发空间" },
  { id: "ws_2", name: "测试空间" },
];
const pageOf = (start, count) => Array.from({ length: count }, (_, i) => ({ storage_key: `ws_1/orphan-${start + i}.bin`, size_bytes: 10 }));
const reconcile = {
  workspace_id: "ws_1",
  orphans: pageOf(0, 100),
  missing: [], skipped: [],
  orphan_count: 250, missing_count: 0, orphan_size_bytes: 2500,
  orphan_offset: 0, orphan_limit: 100, dry_run: true,
};
const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              params: new URLSearchParams(), q: "", page: 1, workspaces, workspace: workspaces[0],
              storageReconcile: reconcile, data: {} };

test("孤儿表第一页显示翻页器：共 250 个、第 1/3 页，上一页禁用", () => {
  const html = renderStorageReconcile(ctx);
  assert.ok(html.includes("共 250 个") && html.includes("1 / 3"), "应显示总数与页码");
  assert.ok(html.includes("ws_1/orphan-0.bin") && html.includes("ws_1/orphan-99.bin"));
  assert.ok(html.includes('data-action="page"'), "应有翻页按钮");
});

test("孤儿表第三页只显示最后一批且页码为 3/3", () => {
  const html = renderStorageReconcile({ ...ctx, page: 3, storageReconcile: { ...reconcile, orphans: pageOf(200, 50), orphan_offset: 200 } });
  assert.ok(html.includes("3 / 3"));
  assert.ok(html.includes("ws_1/orphan-200.bin") && html.includes("ws_1/orphan-249.bin"));
  assert.ok(!html.includes("ws_1/orphan-199.bin"));
});

test("确认清理弹窗在孤儿超 100 个时说明本次只清前 100 个", () => {
  const dialog = administrationDialog({ kind: "storage-reconcile-confirm", item: { workspace_id: "ws_1", workspace_name: "研发空间", orphan_count: 250, orphan_size_bytes: 2500, missing_count: 0, batch_limit: 100 } }, ctx);
  assert.ok(dialog.fields.includes("本次最多清理前 100 个，清理后可继续下一批"));
  const small = administrationDialog({ kind: "storage-reconcile-confirm", item: { workspace_id: "ws_1", workspace_name: "研发空间", orphan_count: 2, orphan_size_bytes: 20, missing_count: 0, batch_limit: 100 } }, ctx);
  assert.ok(small.fields.includes("data-batch-notice hidden"), "孤儿不多时分批提示应隐藏（29-4：提示元素始终渲染，不适用时 hidden，供改选更小批大小时联动显示）");
});

test("分批清理后提示如实报剩余数：有剩余时可继续下一批", async () => {
  const api = { async request() { return { data: { deleted_count: 100, failed: [], remaining_orphan_count: 150 } }; } };
  const checked = new FormData(); checked.set("confirm_reconcile", "on");
  const result = await saveAdministration(api, { kind: "storage-reconcile-confirm", item: { workspace_id: "ws_1" } }, checked, ctx);
  assert.equal(result.toast, "已清理 100 个孤儿文件，还剩 150 个");
});

test("最后一批清完后提示不再报剩余数，失败数仍如实报", async () => {
  const api = { async request() { return { data: { deleted_count: 49, failed: [{ storage_key: "ws_1/bad.bin", reason: "权限不足" }], remaining_orphan_count: 1 } }; } };
  const checked = new FormData(); checked.set("confirm_reconcile", "on");
  const result = await saveAdministration(api, { kind: "storage-reconcile-confirm", item: { workspace_id: "ws_1" } }, checked, ctx);
  assert.equal(result.toast, "已清理 49 个孤儿文件，1 个失败（原因见下方），还剩 1 个");
  const done = { async request() { return { data: { deleted_count: 1, failed: [], remaining_orphan_count: 0 } }; } };
  const cleared = await saveAdministration(done, { kind: "storage-reconcile-confirm", item: { workspace_id: "ws_1" } }, checked, ctx);
  assert.equal(cleared.toast, "已清理 1 个孤儿文件");
});
