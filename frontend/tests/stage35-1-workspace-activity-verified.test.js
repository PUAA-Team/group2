// Stage 35-1 工作空间动态改游标分页（31-2/34-1 残留）：
// 核查结论：不改。规划前提不成立——“工作空间动态”即工作台“近期操作”，
// 是 overview() 里对 AuditEvent 的一次固定 limit(6) 取数，根本没有分页：
// 前端 renderHome 只渲染 ctx.data.activity，不调任何 /activity 接口，
// 也不用翻页器；每次打开工作台都由 /overview 重新取最新 6 条。本文件把
// 上述核查结论钉成测试，防止后轮按同一错误前提重复立项。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { renderHome } from "../live/pages/overview.js";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const workspace = { id: "wsp_1", name: "研发组", owner_id: "usr_1" };
const session = { user: { id: "usr_1", display_name: "甲方", is_admin: true }, access: { actions: ["workspaces.create"] } };
const activity = Array.from({ length: 6 }, (_, index) => ({
  action: "datasets.create", actor_name: `成员${index + 1}`, created_at: "2026-12-01T16:00:00Z",
}));
const ctx = { workspace, workspaces: [workspace], session, templates: [], groups: [], q: "",
  access: { actions: ["models.write", "datasets.write", "members.manage"], quota: {}, role: "admin" },
  data: { counts: {}, recent_jobs: [], activity, pending_items: [] } };

test("工作台近期操作直接渲染 activity 列表，无翻页器", () => {
  const html = renderHome(ctx);
  assert.match(html, /近期操作/);
  for (let index = 1; index <= 6; index += 1) assert.ok(html.includes(`成员${index}`), `应渲染第 ${index} 条动态`);
  assert.doesNotMatch(html, /cursorPager|audit-page|data-page|下一页|上一页/);
});

test("工作台动态无独立接口与游标逻辑：只走 /overview", () => {
  const overview = read("../live/pages/overview.js");
  assert.doesNotMatch(overview, /\/activity/, "不应有独立的动态接口");
  assert.doesNotMatch(overview, /cursor/, "动态渲染不应涉及游标");
  const app = read("../live/app.js");
  assert.match(app, /\/overview/);
  assert.doesNotMatch(app, /\/activity/, "工作台加载不应请求动态接口");
});
