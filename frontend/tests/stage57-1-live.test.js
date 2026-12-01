import test from "node:test";
import assert from "node:assert/strict";
import { loadResults, renderResults } from "../live/results.js";
import { renderWorkflow } from "../live/workflows.js";
import { ASSET_VERSION } from "../live/ui/version.js";

const context = path => ({ path, page: 1, params: new URLSearchParams(), workspace: { id: "w1" },
  access: { actions: ["training.read", "services.write"] }, data: {} });

const jobs = [
  { id: "a", name: "作业甲", kind: "train", status: "succeeded", model_name: "分类", model_version: "v1",
    dataset_name: "数据", dataset_number: 2, device_kind: "cpu", created_at: "2026-11-30T10:00:00Z",
    started_at: "2026-11-30T10:00:00Z", finished_at: "2026-11-30T10:10:00Z", is_mock: false,
    result: { accuracy: 0.82, macro_f1: 0.8, loss: 0.5, samples: 100, labels: ["正向", "负向"], confusion_matrix: [[40, 10], [5, 45]] } },
  { id: "b", name: "<img>", kind: "train", status: "succeeded", model_name: "分类", model_version: "v2",
    dataset_name: "数据", dataset_number: 2, device_kind: "cuda", created_at: "2026-11-30T11:00:00Z",
    started_at: "2026-11-30T11:00:00Z", finished_at: "2026-11-30T11:05:00Z", is_mock: true,
    result: { accuracy: 0.91, macro_f1: 0.85, loss: 0.4, samples: 100 } },
];

const compareData = {
  jobs,
  config_diff: [{ key: "epochs", a: 5, b: 10, same: false }, { key: "seed", a: 42, b: 42, same: true }],
  metrics: [{ key: "accuracy", a: 0.82, b: 0.91 }, { key: "loss", a: 0.5, b: 0.4 }, { key: "samples", a: 100, b: 100 }],
};

test("作业对比保留两条所选ID", async () => {
  const ctx = context("/runs/compare"); ctx.params.append("job_ids", "a"); ctx.params.append("job_ids", "b");
  let endpoint;
  await loadResults({ async request(path) { endpoint = path; return { data: {} }; } }, ctx);
  const query = new URLSearchParams(endpoint.split("?")[1]); assert.deepEqual(query.getAll("job_ids"), ["a", "b"]);
  assert.ok(endpoint.startsWith("/workspaces/w1/jobs/compare?"));
});

test("作业对比渲染指标最佳值、配置差异与结果摘要", () => {
  const ctx = context("/runs/compare"); ctx.data = compareData;
  const html = renderResults(ctx);
  assert.ok(html.includes("作业对比") && html.includes("作业甲"));
  // 最佳值高亮：准确率取高（91.00%）、Loss 取低（0.4000），样本数相同不标注。
  assert.ok(html.includes('<strong class="live-best" title="本组最佳">91.00%</strong>'));
  assert.ok(html.includes('<strong class="live-best" title="本组最佳">0.4000</strong>'));
  assert.ok(!html.includes('<strong class="live-best" title="本组最佳">100</strong>'));
  // 配置差异：epochs 不同加粗、seed 相同不加粗。
  assert.ok(html.includes("<strong>10</strong>") && html.includes("<strong>5</strong>"));
  assert.ok(!html.includes("<strong>42</strong>"));
  assert.ok(html.includes("加粗表示不同"));
  // 结果摘要：两条作业的用时与样本数、第一条的混淆矩阵、演示徽标。
  assert.ok(html.includes("10分") && html.includes("5分") && html.includes("样本数"));
  assert.ok(html.includes("混淆矩阵") && html.includes("演示数据"));
  // 作业名转义：第二条作业名含标记，只输出转义文本。
  assert.ok(html.includes("&lt;img&gt;") && !html.includes("<img>"));
});

test("作业对比缺一条作业时给空态", () => {
  const ctx = context("/runs/compare"); ctx.data = { jobs: [jobs[0]], config_diff: [], metrics: [] };
  assert.ok(renderResults(ctx).includes("请选择两条训练作业进行对比"));
});

test("训练列表可勾选两条作业进对比视图", () => {
  const ctx = context("/runs");
  ctx.data = { data: [{ id: "a", name: "作业甲", kind: "train", status: "running", result: {}, task_type: "text_classification", model_name: "分类", dataset_name: "数据", device_kind: "cpu", created_at: "2026-11-30T10:00:00Z" }] };
  const html = renderWorkflow(ctx);
  assert.ok(html.includes('data-form="job-compare"'));
  assert.ok(html.includes('name="job_ids"') && html.includes("对比所选作业"));
  // 训练作业任何状态都可勾选（配置差异对未完成作业同样有意义），不禁用。
  assert.ok(!/name="job_ids"[^>]*disabled/.test(html));
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage57-10", () => {
  assert.equal(ASSET_VERSION, "stage57-10");
});
