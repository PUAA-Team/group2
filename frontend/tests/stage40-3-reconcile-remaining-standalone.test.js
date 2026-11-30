// Stage 40-3 上次清理失败分区消失时仍展示核对后剩余数（34-2 残留）：
// 失败文件经其他路径被删后，失败清单为空、“上次清理失败”分区消失，
// 但核对后的剩余数仍大于 0 时应单独展示一行剩余数提示；剩余数为 0 时
// 仍不显示；失败仍在时分区内剩余数行不变、不重复展示。
import test from "node:test";
import assert from "node:assert/strict";
import { renderStorageReconcile, storageFailedFromLatest } from "../live/pages/admin.js";

function storageCtx(storageFailed) {
  return {
    workspace: { id: "ws_1", name: "研发空间" },
    workspaces: [{ id: "ws_1", name: "研发空间" }], page: 1,
    storageReconcile: { orphan_count: 1, orphan_size_bytes: 10, missing_count: 0, skipped: [],
      orphans: [{ storage_key: "ws_1/artifacts/orphan-b.bin", size_bytes: 10 }], missing: [] },
    storageFailed,
  };
}

const countOf = (html, text) => (html.match(new RegExp(text, "g")) || []).length;

test("失败文件全被删后分区消失，但核对后的剩余数仍单独展示", () => {
  // 后端核对：失败文件已不在磁盘，清单为空；历史剩余 2，扣掉已删的 0 个
  // 失败文件后仍剩余 2（另有未尝试的孤儿文件），应单独展示剩余数。
  const record = { workspace_id: "ws_1", failed: [], skipped_failed: [],
    deleted_count: 1, remaining_orphan_count: 2 };
  const mapped = storageFailedFromLatest(record, "ws_1");
  assert.notEqual(mapped, null, "剩余数大于 0 时不应再映射为 null");
  const html = renderStorageReconcile(storageCtx(mapped));
  assert.ok(!html.includes("上次清理失败"), "无失败文件时不应出现失败分区标题");
  assert.ok(html.includes("仍剩余 2 个孤儿文件"), "应单独展示核对后的剩余数");
  assert.ok(html.includes("已按磁盘现状核对"), "应注明剩余数已按磁盘现状核对");
  assert.equal(countOf(html, "仍剩余 2 个孤儿文件"), 1, "剩余数提示只应出现一次");
});

test("失败与跳过均为空且剩余数为 0 时不展示", () => {
  const record = { workspace_id: "ws_1", failed: [], skipped_failed: [],
    deleted_count: 2, remaining_orphan_count: 0 };
  assert.equal(storageFailedFromLatest(record, "ws_1"), null);
  const html = renderStorageReconcile(storageCtx(null));
  assert.ok(!html.includes("上次清理失败"), "无失败文件时分区不应显示");
  assert.ok(!html.includes("仍剩余"), "剩余数为 0 时不应显示剩余数提示");
});

test("失败仍在时分区内剩余数行不变，不重复展示", () => {
  const record = { workspace_id: "ws_1",
    failed: [{ storage_key: "ws_1/artifacts/orphan-b.bin", error_type: "PermissionError", reason: "拒绝访问" }],
    skipped_failed: [], deleted_count: 2, remaining_orphan_count: 1 };
  const html = renderStorageReconcile(storageCtx(storageFailedFromLatest(record, "ws_1")));
  assert.ok(html.includes("上次清理失败"), "仍有失败文件时分区应出现");
  assert.ok(html.includes("仍剩余 1 个孤儿文件"), "分区应展示核对后的剩余数");
  assert.equal(countOf(html, "仍剩余 1 个孤儿文件"), 1, "失败仍在时剩余数行只应在分区内出现一次");
});
