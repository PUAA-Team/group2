// Stage 47-1 工作台“最近训练”表 mock 作业打“演示数据”徽标：与 46-3
// 作业列表行同一文案、同一 tone、同一 result.mock 判定口径；Vue 应用
// 复用同一 renderHome，同时覆盖 live 与 Vue 两路渲染；失败 mock 作业
// 的 result 恒为空，表里不打徽标（与 46-3 口径一致，见 47-4）。
import test from "node:test";
import assert from "node:assert/strict";
import { renderHome } from "../live/pages/overview.js";

const workspace = { id: "wsp_1", name: "研发组", owner_id: "usr_1" };
const session = { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["workspaces.create"] } };
const base = { workspace, workspaces: [workspace], session, params: new URLSearchParams(), page: 1, q: "",
  groups: [],
  access: { actions: ["models.write", "datasets.write", "members.manage", "training.read", "training.write", "services.write", "assistants.use", "resources.manage"], quota: {}, role: "admin" },
  data: {}, templates: [] };

const mockLabel = '<span class="status-label" aria-hidden="true">演示数据</span>';
const countLabel = (html, label) => html.split(label).length - 1;

const mockJob = { id: "j1", name: "演示训练", task_type: "text_classification", status: "succeeded",
  result: { mock: true, accuracy: 0.9 }, model_name: "模型A", dataset_name: "数据A",
  created_at: "2026-11-27T00:00:00Z", started_at: "2026-11-27T00:00:00Z", finished_at: "2026-11-27T01:00:00Z" };
const realJob = { ...mockJob, id: "j2", name: "真实训练", result: { accuracy: 0.9 } };
const mockFailedJob = { ...mockJob, id: "j3", name: "演示失败", status: "failed", result: {} };
const noResultJob = { id: "j4", name: "无结果作业", task_type: "text_classification", status: "queued",
  model_name: "模型A", dataset_name: "数据A", created_at: "2026-11-27T00:00:00Z" };

function home(jobs) {
  const html = renderHome({ ...base, data: { counts: { projects: 1, active: 0, queued: 0, succeeded: 1, datasets: 1 },
    recent_jobs: jobs, activity: [], pending_items: [] } });
  assert.equal(typeof html, "string", "工作台未返回字符串");
  assert.ok(!html.includes("undefined"), "工作台泄露了 undefined");
  assert.ok(!html.includes("NaN"), "工作台泄露了 NaN");
  return html;
}

test("最近训练表：mock 作业行在名称链接后打演示数据徽标，真实与无结果作业不打", () => {
  const html = home([mockJob, realJob, noResultJob]);
  assert.equal(countLabel(html, mockLabel), 1, "只有 mock 作业行应恰有一个演示数据徽标");
  // 徽标紧跟在名称链接之后、位于名称单元格内
  assert.ok(html.includes('href="#/runs/j1">演示训练</a><span class="badge badge-muted" data-status="演示数据"'), "徽标应在名称链接之后、名称单元格内");
});

test("失败 mock 作业行因 result 为空不打徽标（与 46-3 口径一致）", () => {
  const html = home([mockFailedJob]);
  assert.ok(!html.includes("演示数据"), "失败 mock 作业的 result 为空时不应打徽标");
  assert.ok(html.includes("演示失败"), "失败作业行本身仍应渲染");
});
