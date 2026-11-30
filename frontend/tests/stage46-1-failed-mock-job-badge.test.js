// Stage 46-1 失败 mock 作业详情页“演示数据”徽标：失败作业的 result 不带
// mock 标记，徽标判定走后端 job_view 补的 is_mock（执行节点名 mock- 前缀
// 或设备型号 mock 前缀）；失败原因卡旁打与成功作业结果区同一文案与 tone
// 的徽标，训练详情与评估/服务详情共用同一 failureSummaryCard。
import test from "node:test";
import assert from "node:assert/strict";
import { failureSummaryCard, renderTrainingDetail } from "../live/job-detail.js";
import { metricChart } from "../live/workflows.js";

const workspace = { id: "wsp_1", name: "研发组", owner_id: "usr_1" };
const session = { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["workspaces.create"] } };
const base = { workspace, workspaces: [workspace], session, params: new URLSearchParams(), page: 1, q: "",
  groups: [], access: { actions: ["models.write", "datasets.write", "members.manage", "training.read", "training.write", "services.write", "assistants.use", "resources.manage"], quota: {}, role: "admin" },
  data: {}, templates: [] };

const mockLabel = '<span class="status-label" aria-hidden="true">演示数据</span>';
const countLabel = (html, label) => html.split(label).length - 1;
const failure = { error_type: "out_of_memory", error_label: "显存不足", failed_at: "2026-11-29T01:00:00Z",
  first_seen_at: "2026-11-29T00:00:00Z", latest_error: "CUDA out of memory" };
const failedJob = { id: "j1", name: "失败的演示作业", kind: "train", status: "failed", task_type: "text_classification",
  model_version_id: "m1", dataset_version_id: "d1", config: { epochs: 10, batch_size: 32, learning_rate: 0.001 },
  snapshot: {}, result: {}, error: "CUDA out of memory", failure,
  queue_reason: null, execution: { started_at: "2026-11-29T00:00:00Z", finished_at: "2026-11-29T01:00:00Z" },
  created_at: "2026-11-29T00:00:00Z" };

function detailCtx(job) {
  return { ...base, params: new URLSearchParams("tab=overview"), data: { item: job, events: [],
    options: { models: [{ id: "m1", name: "文本模型", version: "v1" }], datasets: [{ id: "d1", name: "文本数据", number: 2 }] } } };
}

test("训练详情：失败 mock 作业在失败原因卡打演示数据徽标，真实失败作业不打", () => {
  const html = renderTrainingDetail(detailCtx({ ...failedJob, is_mock: true }), metricChart);
  assert.equal(countLabel(html, mockLabel), 1, "失败 mock 作业应恰有一个演示数据徽标");
  assert.ok(html.indexOf(mockLabel) > html.indexOf("失败原因"), "徽标应在失败原因卡内");
  assert.ok(!html.includes("执行结果"), "失败作业不渲染执行结果区，徽标只在失败原因卡出现");
  const real = renderTrainingDetail(detailCtx({ ...failedJob, is_mock: false }), metricChart);
  assert.ok(!real.includes("演示数据"), "真实失败作业不应出现演示数据徽标");
  const unknown = renderTrainingDetail(detailCtx(failedJob), metricChart);
  assert.ok(!unknown.includes("演示数据"), "未带 is_mock 的失败作业不应出现演示数据徽标");
});

test("失败原因卡：is_mock 为真时徽标与错误标签同在卡头，假时不打、无失败摘要时不渲染", () => {
  const html = failureSummaryCard({ ...failedJob, is_mock: true });
  assert.equal(countLabel(html, mockLabel), 1, "mock 失败作业的失败原因卡应恰有一个演示数据徽标");
  assert.ok(html.indexOf(mockLabel) < html.indexOf("显存不足"), "徽标应在错误标签之前、与之同在卡头");
  assert.ok(!failureSummaryCard({ ...failedJob, is_mock: false }).includes("演示数据"), "真实失败作业的失败原因卡不应打徽标");
  assert.equal(failureSummaryCard({ ...failedJob, is_mock: true, failure: null }), "", "无失败摘要时不渲染卡片");
});
