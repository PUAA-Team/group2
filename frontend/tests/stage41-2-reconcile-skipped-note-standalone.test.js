// Stage 41-2 跳过说明在分区消失时仍单独展示（40-3 残留）：
// 失败文件经其他路径被删后，失败清单为空、“上次清理失败”分区消失，
// 但跳过清单非空时应单独展示一行跳过说明；失败仍在时跳过说明仍在
// 分区内展示、不重复；失败与跳过均为空时不展示。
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

test("失败文件全被删后分区消失，但跳过说明仍单独展示", () => {
  // 后端核对：失败文件已不在磁盘，失败清单为空；跳过清单仍有 2 个
  // 文件（跳过文件仍在磁盘），应单独展示跳过说明。
  const record = { workspace_id: "ws_1", failed: [],
    skipped_failed: [
      { storage_key: "ws_1/artifacts/orphan-a.bin", error_type: "PermissionError", reason: "拒绝访问" },
      { storage_key: "ws_1/artifacts/orphan-c.bin", error_type: "OSError", reason: "设备无空间" },
    ],
    deleted_count: 1, remaining_orphan_count: 2 };
  const mapped = storageFailedFromLatest(record, "ws_1");
  assert.notEqual(mapped, null, "跳过清单非空时不应再映射为 null");
  const html = renderStorageReconcile(storageCtx(mapped));
  assert.ok(!html.includes("上次清理失败"), "无失败文件时不应出现失败分区标题");
  assert.ok(html.includes("已跳过上次失败的 2 个文件"), "应单独展示跳过说明");
  assert.ok(html.includes("取消勾选可重新尝试"), "跳过说明应含重新尝试的提示");
  assert.equal(countOf(html, "已跳过上次失败的 2 个文件"), 1, "跳过说明只应出现一次");
});

test("失败与跳过均为空时不展示跳过说明", () => {
  const record = { workspace_id: "ws_1", failed: [], skipped_failed: [],
    deleted_count: 2, remaining_orphan_count: 0 };
  assert.equal(storageFailedFromLatest(record, "ws_1"), null);
  const html = renderStorageReconcile(storageCtx(null));
  assert.ok(!html.includes("上次清理失败"), "无失败文件时分区不应显示");
  assert.ok(!html.includes("已跳过上次失败的"), "跳过清单为空时不应显示跳过说明");
});

test("失败仍在时跳过说明仍在分区内展示，不重复", () => {
  const record = { workspace_id: "ws_1",
    failed: [{ storage_key: "ws_1/artifacts/orphan-b.bin", error_type: "PermissionError", reason: "拒绝访问" }],
    skipped_failed: [{ storage_key: "ws_1/artifacts/orphan-a.bin", error_type: "OSError", reason: "设备无空间" }],
    deleted_count: 2, remaining_orphan_count: 1 };
  const html = renderStorageReconcile(storageCtx(storageFailedFromLatest(record, "ws_1")));
  assert.ok(html.includes("上次清理失败"), "仍有失败文件时分区应出现");
  assert.ok(html.includes("已跳过上次失败的 1 个文件"), "分区应展示跳过说明");
  assert.equal(countOf(html, "已跳过上次失败的 1 个文件"), 1, "失败仍在时跳过说明只应在分区内出现一次");
});
