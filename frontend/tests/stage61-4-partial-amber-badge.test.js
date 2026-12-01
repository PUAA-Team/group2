// Stage 61-4 “部分完成”徽标单独琥珀 tone（55-1 残留）：管理端审计列表
// 时间线里 partial 行的徽标此前走 badge() 默认 muted tone（55-1 只改了
// 文案、未改 tone 映射表），与“已保存”（绿）“失败”（红）相比视觉区分
// 只靠文案；本轮把“部分完成”映到 warning tone（琥珀，.badge-warning
// 即 var(--amber)/var(--amber-light)，与时间线 is-partial 色点同色），
// 筛选下拉文案与导出不受影响。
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

test("审计列表 partial 行“部分完成”徽标为琥珀 tone", () => {
  const html = renderManagement(auditCtx([
    row({ id: "evt_1", exported_rows: 2 }),
  ]));
  assert.ok(
    html.includes('class="badge badge-warning" data-status="部分完成"'),
    "partial 行徽标应为 badge-warning（琥珀）",
  );
  assert.ok(!html.includes('class="badge badge-muted" data-status="部分完成"'), "partial 行徽标不应再走 muted tone");
  assert.ok(html.includes("（已导出 2 行）"), "partial 行仍应追加已导出行数");
});

test("审计列表 success 与失败行徽标 tone 不变", () => {
  const html = renderManagement(auditCtx([
    row({ id: "evt_2", result: "success" }),
    row({ id: "evt_3", result: "failure" }),
  ]));
  assert.ok(
    html.includes('class="badge badge-success" data-status="已保存"'),
    "success 行徽标仍为 badge-success（绿）",
  );
  assert.ok(
    html.includes('class="badge badge-danger" data-status="失败"'),
    "失败行徽标仍为 badge-danger（红）",
  );
  assert.equal((html.match(/>部分完成<\/span>/g) || []).length, 0, "success 与失败行不应出现“部分完成”");
});
