// Stage 37-1 存储对账 missing 缺失记账清单截断并返回总数（36-3 残留）：
// 后端 missing 只返回前 100 条并另附 missing_count 全量总数，前端缺失记账
// 分区只渲染前 20 条、提示读总数；旧响应无 missing_count 时回落列表长度。
import test from "node:test";
import assert from "node:assert/strict";
import { renderStorageReconcile } from "../live/pages/admin.js";

const workspaces = [
  { id: "ws_1", name: "研发空间" },
  { id: "ws_2", name: "测试空间" },
];
const base = {
  workspace_id: "ws_1",
  orphans: [],
  missing: [],
  skipped: [],
  orphan_count: 0, missing_count: 0, orphan_size_bytes: 0, dry_run: true,
};
const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              params: new URLSearchParams(), q: "", workspaces, workspace: workspaces[0],
              storageReconcile: base, data: {} };

test("缺失记账分区只渲染前 20 条，提示读 missing_count 总数", () => {
  const truncated = Array.from({ length: 100 }, (_, i) => `ws_1/artifacts/missing-${String(i).padStart(3, "0")}.zip`);
  const html = renderStorageReconcile({ ...ctx, storageReconcile: { ...base, missing: truncated, missing_count: 150 } });
  assert.ok(html.includes("缺失记账（仅报告，不处理）"), "应渲染缺失记账分区");
  assert.ok(html.includes("仅显示前 20 条，共 150 条。"), "提示应按总数 150 报数，而非截断后的 100");
  assert.ok(html.includes("missing-019.zip"), "应渲染前 20 条的最后一条");
  assert.ok(!html.includes("missing-020.zip"), "第 21 条起不应渲染");
});

test("旧响应无 missing_count 时回落列表长度", () => {
  const { missing_count: _ignored, ...oldBase } = base;
  const missing = Array.from({ length: 25 }, (_, i) => `ws_1/artifacts/missing-${String(i).padStart(3, "0")}.zip`);
  const html = renderStorageReconcile({ ...ctx, storageReconcile: { ...oldBase, missing } });
  assert.ok(html.includes("仅显示前 20 条，共 25 条。"), "无总数时应按列表长度 25 报数");
  assert.ok(html.includes("缺失记账</span><strong>25</strong>"), "统计条无总数时也应按列表长度报数");
  const few = renderStorageReconcile({ ...ctx, storageReconcile: { ...base, missing: missing.slice(0, 2), missing_count: 2 } });
  assert.ok(!few.includes("仅显示前 20 条"), "总数不超 20 条时不应出现截断提示");
});
