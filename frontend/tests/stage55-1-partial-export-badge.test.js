// Stage 55-1 partial 导出事件徽标改为“部分完成”（54-3 残留）：管理端审计列表
// 的“结果”列上，partial 的 audit.export 事件此前与失败共用“失败”徽标
// （53-3 起的既有口径）；本轮改为三态：success→“已保存”
// partial→“部分完成”、其余→“失败”，行数追加口径（54-3）不变。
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

test("审计列表 partial 导出事件徽标为“部分完成”且仍追加已导出行数", () => {
  const html = renderManagement(auditCtx([
    row({ id: "evt_1", exported_rows: 2 }),
  ]));
  assert.ok(html.includes("部分完成"), "partial 行徽标应为“部分完成”");
  assert.equal((html.match(/>部分完成<\/span>/g) || []).length, 1, "partial 行只打一个“部分完成”徽标");
  assert.ok(html.includes("（已导出 2 行）"), "partial 行仍应追加已导出行数");
});

test("审计列表 success 与失败行的徽标不变", () => {
  const html = renderManagement(auditCtx([
    row({ id: "evt_2", result: "success" }),
    row({ id: "evt_3", result: "failure" }),
  ]));
  assert.ok(html.includes("已保存"), "success 行徽标仍为“已保存”");
  assert.equal((html.match(/>部分完成<\/span>/g) || []).length, 0, "success 与失败行不应出现“部分完成”");
  // 徽标文案在同一徽标里出现 3 次（data-status、aria-label、可见文本），另有
  // “结果”筛选下拉里一个“失败”选项；只数可见文本 span 才是徽标个数。
  assert.equal((html.match(/>失败<\/span>/g) || []).length, 1, "只有失败行打“失败”徽标");
});
