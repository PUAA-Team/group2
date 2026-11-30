// Stage 22-2 工作台与训练详情视觉重做：指标区进行中高亮、最近训练表新增
// 数据集与耗时列、训练详情状态不重复、已用时长与当前进度、执行结果统计条、
// 指标图最新值摘要、日志行数统计。缺失执行记录与指标事件时均回落为 "—"。
import test from "node:test";
import assert from "node:assert/strict";
import { durationText, jobDuration } from "../live/components.js";
import { renderHome } from "../live/pages/overview.js";
import { renderTrainingDetail } from "../live/job-detail.js";
import { metricChart } from "../live/workflows.js";

const workspace = { id: "wsp_1", name: "研发组", owner_id: "usr_1" };
const session = { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["workspaces.create"] } };
const base = { workspace, workspaces: [workspace], session, params: new URLSearchParams(), page: 1, q: "", groups: [],
  access: { actions: ["models.write", "datasets.write", "members.manage", "training.read", "training.write", "services.write", "assistants.use", "resources.manage"], quota: {}, role: "admin" },
  data: {}, templates: [] };

test("时长格式化：秒/分/小时三档与非法输入回落", () => {
  assert.equal(durationText(45000), "45秒");
  assert.equal(durationText(192000), "3分12秒");
  assert.equal(durationText(3600000), "1小时0分");
  assert.equal(durationText(3900000), "1小时5分");
  assert.equal(durationText(null), "—");
  assert.equal(durationText(-1000), "—");
  const done = { status: "succeeded", created_at: "2026-11-27T00:00:00Z", started_at: "2026-11-27T00:00:00Z", finished_at: "2026-11-27T01:00:00Z" };
  assert.equal(jobDuration(done), "1小时0分");
  const running = { status: "running", created_at: "2026-11-27T00:00:00Z", started_at: "2026-11-27T00:00:00Z" };
  assert.equal(jobDuration(running, Date.parse("2026-11-27T00:01:30Z")), "进行中 1分30秒");
  assert.equal(jobDuration({ status: "queued", created_at: null }), "—");
  assert.equal(jobDuration({ status: "draft" }), "—");
});

test("工作台：进行中统计高亮、最近训练表含数据集与耗时列", () => {
  const html = renderHome({ ...base, data: { counts: { projects: 1, active: 2, queued: 0, succeeded: 3, datasets: 4 },
    recent_jobs: [
      { id: "j1", name: "已完成任务", task_type: "text_classification", status: "succeeded", result: { accuracy: 0.9 }, model_name: "模型A", dataset_name: "数据A", created_at: "2026-11-27T00:00:00Z", started_at: "2026-11-27T00:00:00Z", finished_at: "2026-11-27T01:00:00Z" },
      { id: "j2", name: "进行中任务", task_type: "image_classification", status: "running", result: {}, model_name: "模型B", dataset_name: null, created_at: "2026-11-27T00:00:00Z", started_at: "2026-11-27T00:00:00Z" },
    ],
    activity: [], pending_items: [] } });
  assert.ok(html.includes('href="#/runs?status=running"') && html.includes("is-active"), "运行中数量大于 0 应高亮");
  assert.ok(!html.includes('href="#/runs?status=queued" class="is-active"'), "排队为 0 不应高亮");
  assert.ok(html.includes("ds-dash-job-meta"), "最近训练行应有元数据行（类型 · 模型 · 数据集 · 耗时 · 创建时间）");
  assert.ok(html.includes("数据A") && html.includes("1小时0分"), "已完成任务显示数据集与总耗时");
  assert.ok(html.includes("进行中 "), "运行中任务显示进行中耗时");
  assert.ok(!html.includes("undefined") && !html.includes("NaN"));
});

test("训练详情概况：状态只出现一次、已用时长与当前进度齐全、执行结果为统计条", () => {
  const job = { id: "j1", name: "视觉重做验收", kind: "train", status: "succeeded", task_type: "text_classification",
    model_version_id: "m1", dataset_version_id: "d1", config: { epochs: 10, batch_size: 32, learning_rate: 0.001 },
    snapshot: {}, result: { accuracy: 0.9, macro_f1: 0.85, validation_loss: 1.23456, training_samples: 100, validation_samples: 20 },
    queue_reason: null, error: null, execution: { started_at: "2026-11-27T00:00:00Z", finished_at: "2026-11-27T01:00:00Z" },
    artifact_sha256: "abc", artifact_bytes: 2048, output_model_version_id: "mv1", created_at: "2026-11-27T00:00:00Z" };
  const ctx = { ...base, params: new URLSearchParams("tab=overview"), data: { item: job,
    events: [{ type: "metric", payload: { epoch: 3, loss: 1.2, val_loss: 1.1 } }],
    options: { models: [{ id: "m1", name: "文本模型", version: "v1" }], datasets: [{ id: "d1", name: "文本数据", number: 2 }] } } };
  const html = renderTrainingDetail(ctx, metricChart);
  assert.ok(html.includes('<span class="status-label" aria-hidden="true">已完成</span>'), "执行信息卡头应有状态徽标");
  assert.equal(html.match(/<span class="status-label" aria-hidden="true">已完成<\/span>/g).length, 1, "状态可见文字只应出现一次");
  assert.ok(!html.includes('</span>已完成<'), "徽标后不应再跟一段重复的纯文本状态");
  assert.ok(html.includes("已用时长") && html.includes("1小时0分"));
  assert.ok(html.includes("当前进度") && html.includes("第 3 / 10 轮") && html.includes('data-progress="30"'));
  assert.ok(html.includes("console-summary-three") && html.includes("90.0%") && html.includes("0.850"));
  assert.ok(html.includes("训练样本") && html.includes("100"));
  assert.ok(!html.includes("undefined") && !html.includes("NaN"));
});

test("训练详情概况：无执行记录与无指标事件时时长与进度回落为横线", () => {
  const job = { id: "j1", name: "草稿任务", kind: "train", status: "draft", task_type: "text_classification",
    model_version_id: "m1", dataset_version_id: "d1", config: { epochs: 10 }, snapshot: {}, result: {},
    queue_reason: null, error: null, execution: null, created_at: "2026-11-27T00:00:00Z" };
  const ctx = { ...base, params: new URLSearchParams("tab=overview"), data: { item: job, events: [], options: { models: [], datasets: [] } } };
  const html = renderTrainingDetail(ctx, metricChart);
  assert.ok(html.includes("已用时长") && html.includes("当前进度"));
  assert.ok(!html.includes("undefined") && !html.includes("NaN"));
});

test("训练详情指标页：图表给出最新一轮数值摘要", () => {
  const job = { id: "j1", name: "指标任务", kind: "train", status: "running", task_type: "text_classification",
    model_version_id: "m1", dataset_version_id: "d1", config: { epochs: 10 }, snapshot: {}, result: {},
    queue_reason: null, error: null, execution: { started_at: "2026-11-27T00:00:00Z", finished_at: null }, created_at: "2026-11-27T00:00:00Z" };
  const events = [{ type: "metric", payload: { epoch: 1, loss: 1.5, val_loss: 1.4 } }, { type: "metric", payload: { epoch: 2, loss: 1.2, val_loss: 1.1 } }];
  const ctx = { ...base, params: new URLSearchParams("tab=metrics"), data: { item: job, events, options: { models: [], datasets: [] } } };
  const html = renderTrainingDetail(ctx, metricChart);
  assert.ok(html.includes("最新（Epoch 2）") && html.includes("loss 1.2000") && html.includes("val_loss 1.1000"));
  assert.ok(!html.includes("undefined") && !html.includes("NaN"));
});

test("训练详情日志页：行数统计区分总数与搜索匹配数", () => {
  const job = { id: "j1", name: "日志任务", kind: "train", status: "running", task_type: "text_classification",
    model_version_id: "m1", dataset_version_id: "d1", config: {}, snapshot: {}, result: {},
    queue_reason: null, error: null, execution: null, created_at: "2026-11-27T00:00:00Z" };
  const events = [{ type: "log", payload: { message: "INFO 开始" } }, { type: "log", payload: { message: "ERROR 失败" } }, { type: "log", payload: { message: "INFO 结束" } }];
  const all = renderTrainingDetail({ ...base, params: new URLSearchParams("tab=logs"), data: { item: job, events, options: { models: [], datasets: [] } } }, metricChart);
  assert.ok(all.includes("共 3 行") && !all.includes("匹配"));
  const filtered = renderTrainingDetail({ ...base, params: new URLSearchParams("tab=logs&log_q=ERROR"), data: { item: job, events, options: { models: [], datasets: [] } } }, metricChart);
  assert.ok(filtered.includes("共 3 行 · 匹配 1 行") && filtered.includes("ERROR 失败") && !filtered.includes("INFO 开始"));
});
