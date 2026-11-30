// Stage 32-3 工作空间审计死代码分支清理（31-2 残留）：live/app.js
// 与 Vue 应用 WorkspaceContent.vue 里的工作空间审计分支（renderAudit）
// 因 isManagementPage 先命中而已是死代码，实际生效的是管理端目录审计
//（GET /api/v1/admin/asset-catalog/audit → renderManagement）；本轮
// 核查确认无调用后删除该分支与 renderAudit，后端工作空间审计接口
// （GET /workspaces/{id}/audit）保留作兼容。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as adminPages from "../live/pages/admin.js";
import { renderManagement } from "../live/administration.js";

const readSource = relative => readFileSync(new URL(relative, import.meta.url), "utf8");

test("live/pages/admin.js 不再导出 renderAudit（仅旧版 js/ 控制台保留同名函数，不属本轮范围）", () => {
  assert.ok(!("renderAudit" in adminPages), "renderAudit 应已删除");
  assert.equal(typeof adminPages.renderUsers, "function", "renderUsers 应保留");
  assert.equal(typeof adminPages.renderSessions, "function", "renderSessions 应保留");
});

test("两个渲染入口不再引用 renderAudit，两个加载入口不再请求工作空间审计接口", () => {
  const liveApp = readSource("../live/app.js");
  assert.ok(!liveApp.includes("renderAudit"), "live/app.js 不应再引用 renderAudit");
  assert.ok(!liveApp.includes("`${base}/audit`"), "live/app.js 不应再请求工作空间审计接口");
  assert.ok(!liveApp.includes("audit-object-types"), "随死分支删除，audit-object-types 的拉取也不应再出现");
  const workspaceContent = readSource("../web/src/views/WorkspaceContent.vue");
  assert.ok(!workspaceContent.includes("renderAudit"), "Vue 应用渲染入口不应再引用 renderAudit");
  const store = readSource("../web/src/stores/app.ts");
  assert.ok(!store.includes("`${base}/audit`"), "Vue 应用加载入口不应再请求工作空间审计接口");
});

test("管理端审计页仍走 renderManagement，行为不变", () => {
  const row = { created_at: "2026-11-27T08:00:00Z", action: "workspaces.create", actor_name: "管理",
    workspace_name: "研发组", target_id: "w1", result: "success", error_code: null, request_id: "req-1" };
  const base = { workspace: { id: "w1", name: "研发组" }, workspaces: [{ id: "w1", name: "研发组" }],
    session: { user: { id: "u1", display_name: "管理", is_admin: true } }, params: new URLSearchParams(),
    page: 1, q: "", access: { actions: [] }, data: {} };
  const pagination = { page: 1, page_size: 20, next_cursor: null, has_more: false };
  const html = renderManagement({ ...base, path: "/admin/audit",
    data: { data: [row], pagination: { ...pagination, has_more: true, next_cursor: "Y3Vyc29y" } } });
  assert.ok(html.includes("操作记录"), "审计页标题应为操作记录");
  assert.ok(html.includes("创建空间"), "操作应显示中文标签");
  assert.ok(html.includes("第 1 页"), "审计列表应走游标翻页器");
  assert.ok(html.includes("Y3Vyc29y"), "下一页应带后端返回的游标");
  const empty = renderManagement({ ...base, path: "/admin/audit", data: { data: [], pagination } });
  assert.ok(empty.includes("暂无操作记录"), "无记录时空态应区分");
});
