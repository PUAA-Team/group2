// Stage 46-3 作业列表行 mock 作业打“演示数据”徽标：判定走列表行已有的
// result.mock（与 45-1 详情页同一文案与 tone）；失败作业行同样打，46-1
// 的节点判定只用于详情页、不扩展到列表行。
import test from "node:test";
import assert from "node:assert/strict";
import { renderWorkflow } from "../live/workflows.js";

const workspace = { id: "wsp_1", name: "研发组" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "", groups: [],
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true } },
  access: { actions: ["models.write", "datasets.write", "training.read", "training.write", "services.write", "assistants.use"], quota: {}, role: "admin" },
  templates: [] };
const pagination = { total: 4, page: 1, page_size: 20 };

const mockLabel = '<span class="status-label" aria-hidden="true">演示数据</span>';
const countLabel = (html, label) => html.split(label).length - 1;

function jobsCtx(jobs, path = "/runs") {
  return { ...base, path, data: { data: jobs, pagination, projects: [] } };
}

const mockJob = { id: "j1", name: "演示训练", task_type: "text_classification", status: "succeeded", device_kind: "cpu",
  result: { mock: true, accuracy: 0.9, macro_f1: 0.85, validation_loss: 1.2345 }, model_name: "模型A",
  dataset_name: "数据A", dataset_number: 2, created_at: "2026-11-27T00:00:00Z" };
const mockFailedJob = { ...mockJob, id: "j2", name: "演示失败", status: "failed", result: { mock: true }, error: "CUDA out of memory" };
const realJob = { ...mockJob, id: "j3", name: "真实训练", result: { accuracy: 0.9, macro_f1: 0.85, validation_loss: 1.2345 } };
const noResultJob = { id: "j4", name: "无结果作业", task_type: "text_classification", status: "queued", device_kind: "cpu",
  model_name: "模型A", dataset_name: "数据A", dataset_number: 2, created_at: "2026-11-27T00:00:00Z" };

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("作业列表：mock 作业行在名称旁打演示数据徽标，真实与无结果作业不打，失败 mock 作业同样打", () => {
  const html = check(renderWorkflow(jobsCtx([mockJob, mockFailedJob, realJob, noResultJob])), "作业列表 mock 徽标");
  assert.equal(countLabel(html, mockLabel), 2, "两行 mock 作业应恰有两个演示数据徽标");
  // 徽标紧跟在名称省略 span 之后、位于名称单元格内，而非状态列
  assert.ok(html.includes('</a></span><span class="badge badge-muted" data-status="演示数据"'), "徽标应在名称链接之后、名称单元格内");
});

test("评估列表同样打徽标，result 缺失时不打", () => {
  const html = check(renderWorkflow(jobsCtx([{ ...mockJob, kind: "evaluate" }], "/evaluation")), "评估列表 mock 徽标");
  assert.equal(countLabel(html, mockLabel), 1, "评估列表的 mock 作业行应恰有一个演示数据徽标");
  const plain = check(renderWorkflow(jobsCtx([{ ...mockJob, result: {} }])), "空 result 不打徽标");
  assert.ok(!plain.includes("演示数据"), "result 为空对象时不应打徽标");
});
