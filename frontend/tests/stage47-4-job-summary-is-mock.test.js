// Stage 47-4 作业列表行失败 mock 作业徽标口径统一（46-3 残留）：job_summary
// 增加 is_mock（46-1 的节点判定口径），作业列表行与工作台最近训练表的
// 徽标判定由 result.mock 改为 is_mock || result.mock——失败 mock 作业的
// result 恒为空，靠 is_mock 也能打上徽标；result.mock 保留作旧响应/无
// is_mock 字段时的回落。
import test from "node:test";
import assert from "node:assert/strict";
import { renderWorkflow } from "../live/workflows.js";
import { renderHome } from "../live/pages/overview.js";

const workspace = { id: "wsp_1", name: "研发组", owner_id: "usr_1" };
const session = { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["workspaces.create"] } };
const base = { workspace, workspaces: [workspace], session, params: new URLSearchParams(), page: 1, q: "",
  groups: [],
  access: { actions: ["models.write", "datasets.write", "members.manage", "training.read", "training.write", "services.write", "assistants.use", "resources.manage"], quota: {}, role: "admin" },
  data: {}, templates: [] };
const pagination = { total: 5, page: 1, page_size: 20 };

const mockLabel = '<span class="status-label" aria-hidden="true">演示数据</span>';
const countLabel = (html, label) => html.split(label).length - 1;

const mockJob = { id: "j1", name: "演示训练", task_type: "text_classification", status: "succeeded", device_kind: "cpu",
  is_mock: true, result: { mock: true, accuracy: 0.9, macro_f1: 0.85, validation_loss: 1.2345 }, model_name: "模型A",
  dataset_name: "数据A", dataset_number: 2, created_at: "2026-11-27T00:00:00Z" };
const mockFailedJob = { ...mockJob, id: "j2", name: "演示失败", status: "failed", is_mock: true, result: {}, error: "CUDA out of memory" };
const legacyMockJob = { ...mockJob, id: "j3", name: "旧响应演示", is_mock: undefined, result: { mock: true, accuracy: 0.9 } };
const realJob = { ...mockJob, id: "j4", name: "真实训练", is_mock: false, result: { accuracy: 0.9, macro_f1: 0.85, validation_loss: 1.2345 } };
const noResultJob = { id: "j5", name: "无结果作业", task_type: "text_classification", status: "queued", device_kind: "cpu",
  is_mock: false, model_name: "模型A", dataset_name: "数据A", dataset_number: 2, created_at: "2026-11-27T00:00:00Z" };

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("作业列表：失败 mock 作业行靠 is_mock 打徽标，旧响应无 is_mock 时仍走 result.mock，真实作业不打", () => {
  const html = check(renderWorkflow({ ...base, path: "/runs",
    data: { data: [mockJob, mockFailedJob, legacyMockJob, realJob, noResultJob], pagination, projects: [] } }), "作业列表 mock 徽标口径统一");
  assert.equal(countLabel(html, mockLabel), 3, "成功/失败/旧响应三行 mock 作业应恰有三个演示数据徽标");
  assert.ok(html.includes('演示失败</a></span><span class="badge badge-muted" data-status="演示数据"'), "失败 mock 作业行应在名称后打徽标");
});

test("工作台最近训练表：失败 mock 作业行靠 is_mock 打徽标，真实与无结果作业不打", () => {
  const html = check(renderHome({ ...base, data: { counts: { projects: 1, active: 0, queued: 0, succeeded: 1, datasets: 1 },
    recent_jobs: [mockJob, mockFailedJob, realJob, noResultJob], activity: [], pending_items: [] } }), "最近训练表 mock 徽标口径统一");
  assert.equal(countLabel(html, mockLabel), 2, "成功与失败两行 mock 作业应恰有两个演示数据徽标");
  assert.ok(html.includes('href="#/runs/j2">演示失败</a><span class="badge badge-muted" data-status="演示数据"'), "失败 mock 作业行应在名称链接后打徽标");
});
