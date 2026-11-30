// Stage 33-2 上次清理失败分区按磁盘现状核对（32-5 残留）：失败清单记在
// 审计事件详情里是清理当时的快照；文件若在清理后经其他路径被删掉，
// 下一次清理前不应再显示在“上次清理失败”分区里。核对在后端
// latest_reconcile_failures 里做（按 storage_key 查磁盘，已不在磁盘
// 的不再返回）；前端分区直接渲染接口返回的清单，本文件钉住该契约：
// 接口返回的已过滤清单里没有的文件，分区里也不应出现。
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

test("分区只展示接口返回的失败文件：已删文件不在返回清单里时分区里也不出现", () => {
  // 后端核对后只返回仍在磁盘的 orphan-b；经其他路径被删的 orphan-a
  // 已不在返回清单里，分区里也不应出现它的 key。
  const filtered = { workspace_id: "ws_1",
    failed: [{ storage_key: "ws_1/artifacts/orphan-b.bin", error_type: "PermissionError", reason: "拒绝访问" }],
    skipped_failed: [], deleted_count: 2, remaining_orphan_count: 1 };
  const html = renderStorageReconcile(storageCtx(storageFailedFromLatest(filtered, "ws_1")));
  assert.ok(html.includes("上次清理失败"), "仍有失败文件时分区应出现");
  assert.ok(html.includes("ws_1/artifacts/orphan-b.bin"), "仍在磁盘的失败文件应展示");
  assert.ok(!html.includes("orphan-a.bin"), "已删文件不应出现在分区里");
});

test("核对后失败与跳过均为空时分区消失（读回记录映射为 null）", () => {
  const filtered = { workspace_id: "ws_1", failed: [], skipped_failed: [],
    deleted_count: 2, remaining_orphan_count: 0 };
  assert.equal(storageFailedFromLatest(filtered, "ws_1"), null);
  const html = renderStorageReconcile(storageCtx(null));
  assert.ok(!html.includes("上次清理失败"), "核对后无失败文件时分区不应显示");
});
