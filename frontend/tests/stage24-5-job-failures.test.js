// Stage 24-5 训练作业失败原因聚合：作业列表顶部失败原因分组条（按错误类型
// 计数、首次出现时间与最近错误行，点击进失败筛选）；详情页失败作业错误摘要
// 置顶（错误类型/失败时间/该类型首次出现/最近错误行），空错误兜底为“未记录原因”。
import test from "node:test";
import assert from "node:assert/strict";
import { renderWorkflow, failureSummaryStrip, metricChart } from "../live/workflows.js";
import { renderTrainingDetail, failureSummaryCard } from "../live/job-detail.js";

const XSS = '<script>alert("x")</script>';
const workspace = { id: "wsp_1", name: "研发组" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "", groups: [],
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true } },
  access: { actions: ["models.write", "datasets.write", "training.read", "training.write", "services.write", "assistants.use"], quota: {}, role: "admin" },
  templates: [] };
const pagination = { total: 2, page: 1, page_size: 20 };
const summary = { total_failed: 3, groups: [
  { error_type: "out_of_memory", error_label: "显存不足", count: 2,
    first_seen_at: "2026-11-10T10:00:00Z", last_seen_at: "2026-11-11T10:00:00Z",
    latest_job_id: "j2", latest_job_name: "显存爆了2", latest_error: "CUDA out of memory" },
  { error_type: "empty_error", error_label: "未记录原因", count: 1,
    first_seen_at: "2026-11-13T10:00:00Z", last_seen_at: "2026-11-13T10:00:00Z",
    latest_job_id: "j3", latest_job_name: "没写原因", latest_error: null },
] };

function jobsCtx(overrides = {}) {
  return { ...base, path: "/runs", ...overrides,
    data: { data: [
      { id: "j1", name: "失败任务", task_type: "text_classification", status: "failed", device_kind: "cuda",
        result: {}, model_name: "模型A", dataset_name: "数据A", dataset_number: 2, created_at: "2026-11-27T00:00:00Z" },
    ], pagination, projects: [], failureSummary: summary, ...(overrides.data || {}) } };
}

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("<script>alert"), `${label} 输出未转义的 script`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("作业列表：失败原因分组条按类型计数，含首次出现与最近错误，点击进该类型筛选", () => {
  const html = check(renderWorkflow(jobsCtx()), "训练列表失败原因条");
  assert.ok(html.includes("失败原因"), "应有失败原因分组条");
  assert.ok(html.includes("显存不足") && html.includes("2 次"), "显存不足组应计 2 次");
  assert.ok(html.includes("未记录原因") && html.includes("1 次"), "未记录原因组应计 1 次");
  assert.ok(html.includes("3 个失败任务"), "应汇总失败任务总数");
  assert.ok(html.includes("CUDA out of memory"), "应展示最近错误行");
  assert.ok(html.includes('href="#/runs?status=failed&failure_type=out_of_memory"'), "分组应链接到按错误类型筛选");
});

test("作业列表：无失败作业或未加载到聚合时不渲染分组条", () => {
  const empty = check(renderWorkflow(jobsCtx({ data: { failureSummary: { total_failed: 0, groups: [] } } })), "无失败列表");
  assert.ok(!empty.includes("失败原因汇总"), "无失败作业时不应出现分组条");
  const missing = check(renderWorkflow(jobsCtx({ data: { failureSummary: null } })), "聚合缺失列表");
  assert.ok(!missing.includes("失败原因汇总"), "聚合未加载时不应出现分组条");
  assert.equal(failureSummaryStrip({ data: { failureSummary: null } }), "");
});

test("训练详情：失败作业错误摘要置顶，含类型、失败时间、首次出现与最近错误", () => {
  const job = { id: "j1", name: "失败任务", kind: "train", status: "failed", task_type: "text_classification",
    model_version_id: "mv1", dataset_version_id: "dv1", config: { epochs: 2 }, snapshot: { task_type: "text_classification" },
    result: {}, error: "CUDA out of memory",
    failure: { error_type: "out_of_memory", error_label: "显存不足", failed_at: "2026-11-12T10:00:00Z",
      first_seen_at: "2026-11-10T10:00:00Z", latest_error: "CUDA out of memory" },
    execution: { finished_at: "2026-11-12T10:00:00Z" }, created_at: "2026-11-10T10:00:00Z" };
  const ctx = { ...base, data: { item: job, events: [], options: { models: [], datasets: [] } } };
  const html = check(renderTrainingDetail(ctx, metricChart), "训练详情失败摘要");
  assert.ok(html.includes("失败原因") && html.includes("显存不足"), "应置顶失败原因卡片");
  assert.ok(html.includes("失败时间") && html.includes("该类型首次出现"), "应有失败时间与首次出现时间");
  assert.ok(html.includes("CUDA out of memory"), "应展示最近错误行");
  // 摘要卡片在完整错误文本之前
  assert.ok(html.indexOf("失败原因") < html.indexOf("notice-danger"), "错误摘要应置顶于完整错误之前");
  // 空错误兜底：最近错误为空时显示“—”，不泄露 undefined
  const empty = { ...job, error: null, failure: { ...job.failure, error_label: "未记录原因", latest_error: null } };
  const emptyHtml = check(renderTrainingDetail({ ...ctx, data: { ...ctx.data, item: empty } }, metricChart), "训练详情空错误");
  assert.ok(emptyHtml.includes("未记录原因") && emptyHtml.includes("最近错误"));
});

test("评估/服务详情：失败作业同样展示错误摘要卡片", () => {
  const job = { id: "j9", name: "评估失败", kind: "evaluate", status: "failed", task_type: "text_classification",
    model_version_id: "mv1", dataset_version_id: "dv1", config: {}, snapshot: { task_type: "text_classification" },
    result: {}, error: "执行超时", failure: { error_type: "timeout", error_label: "执行超时",
      failed_at: "2026-11-12T10:00:00Z", first_seen_at: "2026-11-12T10:00:00Z", latest_error: "执行超时" },
    created_at: "2026-11-12T10:00:00Z" };
  const html = check(renderWorkflow({ ...base, path: "/runs",
    data: { item: job, events: [], options: { models: [], datasets: [] } } }), "评估详情失败摘要");
  assert.ok(html.includes("失败原因") && html.includes("执行超时"));
  assert.equal(failureSummaryCard({}), "");
  assert.equal(failureSummaryCard({ failure: null }), "");
});

test("失败原因展示转义错误文本，不输出未转义标记", () => {
  const evil = { total_failed: 1, groups: [{ error_type: "unclassified", error_label: "未分类", count: 1,
    first_seen_at: "2026-11-12T10:00:00Z", last_seen_at: "2026-11-12T10:00:00Z",
    latest_job_id: "j1", latest_job_name: "x", latest_error: XSS }] };
  const html = check(renderWorkflow(jobsCtx({ data: { failureSummary: evil } })), "失败原因转义");
  assert.ok(html.includes("&lt;script&gt;"), "最近错误行应转义");
  const card = failureSummaryCard({ failure: { error_type: "unclassified", error_label: "未分类",
    failed_at: "2026-11-12T10:00:00Z", first_seen_at: "2026-11-12T10:00:00Z", latest_error: XSS } });
  assert.ok(card.includes("&lt;script&gt;") && !card.includes("<script>alert"), "详情卡片最近错误应转义");
});
