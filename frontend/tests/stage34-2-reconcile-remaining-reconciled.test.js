// Stage 34-2 上次清理失败分区剩余数按磁盘现状核对（33-2 残留）：
// latest-failures 返回的 remaining_orphan_count 自本轮起是核对后的值
// （历史剩余数减去两路清单里已确认不在磁盘的文件数），分区在失败清单
// 下方展示该剩余数；剩余数为 0 时不显示该行。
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

test("分区显示核对后的剩余孤儿数", () => {
  const record = { workspace_id: "ws_1",
    failed: [{ storage_key: "ws_1/artifacts/orphan-b.bin", error_type: "PermissionError", reason: "拒绝访问" }],
    skipped_failed: [], deleted_count: 2, remaining_orphan_count: 1 };
  const html = renderStorageReconcile(storageCtx(storageFailedFromLatest(record, "ws_1")));
  assert.ok(html.includes("上次清理失败"), "仍有失败文件时分区应出现");
  assert.ok(html.includes("仍剩余 1 个孤儿文件"), "分区应展示核对后的剩余数");
  assert.ok(html.includes("已按磁盘现状核对"), "应注明剩余数已按磁盘现状核对");
});

test("剩余数为 0 时分区不显示剩余数行", () => {
  // 失败文件经其他路径被删后清单为空时 storageFailedFromLatest 为 null，
  // 分区消失；这里用另一构造：失败仍在、但剩余数为 0（历史剩余已扣完），
  // 分区出现但不显示剩余数行。
  const record = { workspace_id: "ws_1",
    failed: [{ storage_key: "ws_1/artifacts/orphan-b.bin", error_type: "PermissionError", reason: "拒绝访问" }],
    skipped_failed: [], deleted_count: 2, remaining_orphan_count: 0 };
  const html = renderStorageReconcile(storageCtx(storageFailedFromLatest(record, "ws_1")));
  assert.ok(html.includes("上次清理失败"), "仍有失败文件时分区应出现");
  assert.ok(!html.includes("仍剩余"), "剩余数为 0 时不应显示剩余数行");
});

test("核对后剩余数随清单缩减：跳过文件被删后剩余数只减已确认不在磁盘的 1 个", () => {
  // 后端核对：历史剩余 2，跳过的 a 已不在磁盘，剩余数降为 1；
  // 分区展示核对后的 1，而不是历史的 2。
  const record = { workspace_id: "ws_1",
    failed: [{ storage_key: "ws_1/artifacts/orphan-b.bin", error_type: "PermissionError", reason: "拒绝访问" }],
    skipped_failed: [], deleted_count: 1, remaining_orphan_count: 1 };
  const html = renderStorageReconcile(storageCtx(storageFailedFromLatest(record, "ws_1")));
  assert.ok(html.includes("仍剩余 1 个孤儿文件"), "分区应展示核对后的剩余数 1");
  assert.ok(!html.includes("仍剩余 2 个孤儿文件"), "不应展示核对前的历史剩余数 2");
});
