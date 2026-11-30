// Stage 36-3 存储对账 skipped 暂存清单截断并返回总数（35-5 残留）：
// 后端 skipped 只返回前 100 条并另附 skipped_count 全量总数，前端统计条
// 与提示改读总数；旧响应无 skipped_count 时回落列表长度。
import test from "node:test";
import assert from "node:assert/strict";
import { renderStorageReconcile } from "../live/pages/admin.js";

const workspaces = [
  { id: "ws_1", name: "研发空间" },
  { id: "ws_2", name: "测试空间" },
];
const base = {
  workspace_id: "ws_1",
  orphans: [{ storage_key: "ws_1/datasets/abc123.bin", size_bytes: 2048 }],
  missing: [],
  orphan_count: 1, missing_count: 0, orphan_size_bytes: 2048, dry_run: true,
};
const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              params: new URLSearchParams(), q: "", workspaces, workspace: workspaces[0],
              storageReconcile: base, data: {} };

test("统计条与提示读 skipped_count 总数，不只读截断后的清单长度", () => {
  const truncated = Array.from({ length: 100 }, (_, i) => ({ storage_key: `ws_1/uploads/part-${String(i).padStart(3, "0")}.upload`, reason: "进行中的上传暂存文件" }));
  const html = renderStorageReconcile({ ...ctx, storageReconcile: { ...base, skipped: truncated, skipped_count: 150 } });
  assert.ok(html.includes("跳过暂存文件") && html.includes(">150<"), "统计条应显示总数 150 而非截断后的 100");
  assert.ok(html.includes("进行中的上传暂存文件 150 个"), "提示应按总数 150 报数");
});

test("旧响应无 skipped_count 时回落列表长度", () => {
  const html = renderStorageReconcile({ ...ctx, storageReconcile: { ...base, skipped: [{ storage_key: "ws_1/uploads/tmp.upload", reason: "进行中的上传暂存文件" }] } });
  assert.ok(html.includes("进行中的上传暂存文件 1 个"), "无总数时应按列表长度报数");
  const clean = renderStorageReconcile({ ...ctx, storageReconcile: { ...base, skipped: [], skipped_count: 0 } });
  assert.ok(!clean.includes("进行中的上传暂存文件"), "总数为 0 时不应出现跳过暂存说明");
});
