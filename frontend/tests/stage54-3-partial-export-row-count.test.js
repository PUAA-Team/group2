// Stage 54-3 partial 导出事件行数在审计列表展示（53-3 残留）：管理端审计列表
// 的“结果”列对 partial 的 audit.export 事件追加“（已导出 N 行）”，只读行上的
// exported_rows；非 partial 事件与缺字段行不改动。
import test from "node:test";
import assert from "node:assert/strict";
import { renderManagement } from "../live/administration.js";

function auditCtx(rows) {
  return {
    path: "/admin/audit", page: 1, q: "", params: new URLSearchParams(),
    workspaces: [{ id: "ws_1", name: "研发空间" }],
    session: { user: { id: "usr_1", display_name: "管理员" } },
    access: { actions: [] },
    data: { data: rows, pagination: { page: 1, page_size: 20, next_cursor: null, has_more: false } },
  };
}

const row = overrides => ({
  id: "evt_1", created_at: "2026-11-20T16:00:00+00:00", action: "audit.export",
  actor_name: "管理员", workspace_name: "研发空间", target_id: "audit",
  result: "partial", error_code: null, request_id: "req_1", ...overrides,
});

test("审计列表 partial 导出事件结果列追加已导出行数，非 partial 与缺字段行不变", () => {
  const html = renderManagement(auditCtx([
    row({ id: "evt_1", exported_rows: 2 }),
    row({ id: "evt_2", result: "success", exported_rows: 5 }),
    row({ id: "evt_3" }),
  ]));
  assert.ok(html.includes("（已导出 2 行）"), "partial 行应追加已导出行数");
  assert.ok(!html.includes("（已导出 5 行）"), "success 行不应追加行数");
  assert.equal((html.match(/已导出/g) || []).length, 1, "只有 partial 带行数的行追加一次");
});
