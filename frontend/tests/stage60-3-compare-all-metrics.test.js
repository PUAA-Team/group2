// Stage 60-3 对比页训练曲线扩展到全部共有数值指标：后端 curves 已带出
// 全部数值键，前端按共有指标各画一张叠加图，详情页概况 tab 同样扩展。
import test from "node:test";
import assert from "node:assert/strict";
import { compareChart, curveMetricLabel, curveMetricPairs, mockCurvePoints, sharedCurveMetrics } from "../live/training-curves.js";
import { renderTrainingDetail } from "../live/job-detail.js";
import { metricChart } from "../live/workflows.js";
import { renderResults } from "../live/results.js";
import { ASSET_VERSION } from "../live/ui/version.js";

const workspace = { id: "wsp_1", name: "研发组", owner_id: "usr_1" };
const session = { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["workspaces.create"] } };
const base = { workspace, workspaces: [workspace], session, params: new URLSearchParams(), page: 1, q: "", groups: [],
  access: { actions: ["models.write", "datasets.write", "members.manage", "training.read", "training.write", "services.write", "assistants.use", "resources.manage"], quota: {}, role: "admin" },
  data: {}, templates: [] };

const mockJob = { id: "job-mock", name: "演示作业", kind: "train", status: "succeeded", task_type: "text_classification",
  model_version_id: "m1", dataset_version_id: "d1", config: { epochs: 5, batch_size: 8, learning_rate: 0.01, seed: 42 },
  snapshot: {}, result: { accuracy: 0.9, macro_f1: 0.85, loss: 0.2, mock: true }, is_mock: true,
  queue_reason: null, error: null, execution: { started_at: "2026-11-30T10:00:00Z", finished_at: "2026-11-30T10:10:00Z" },
  created_at: "2026-11-30T10:00:00Z" };
const realJob = { ...mockJob, id: "job-real", name: "真实作业", is_mock: false, result: { accuracy: 0.9, macro_f1: 0.85, loss: 0.2 } };
const detailCtx = (job, events, tab = "overview") => ({ ...base, params: new URLSearchParams(`tab=${tab}`),
  data: { item: job, events, options: { models: [{ id: "m1", name: "文本模型", version: "v1" }], datasets: [{ id: "d1", name: "文本数据", number: 2 }] } } });

test("共有指标配对：只取两条作业都有的训练键，val_ 对照一方有值即画虚线", () => {
  const a = [{ epoch: 1, loss: 2.0, val_loss: 2.1, f1: 0.4, val_f1: 0.38, perplexity: 9.1 },
    { epoch: 2, loss: 1.2, f1: 0.65 }];
  const b = [{ epoch: 1, loss: 2.2, accuracy: 0.45, val_accuracy: 0.43, f1: 0.35, val_f1: 0.33 },
    { epoch: 2, loss: 1.5, accuracy: 0.65, f1: 0.6, val_f1: 0.58 }];
  assert.deepEqual(sharedCurveMetrics(a, b), [
    { key: "loss", valKey: "val_loss" }, { key: "f1", valKey: "val_f1" }]);
  // accuracy 只在乙有、perplexity 只在甲有，都不共有，不成图。
  assert.ok(!sharedCurveMetrics(a, b).some(pair => pair.key === "accuracy" || pair.key === "perplexity"));
  // 只有 val_ 一侧时自成一对、只画虚线；排序仍为 loss 在前。
  const c = [{ epoch: 1, val_f1: 0.38, loss: 2.0 }], d = [{ epoch: 1, val_f1: 0.33, loss: 2.2 }];
  assert.deepEqual(sharedCurveMetrics(c, d), [
    { key: "loss", valKey: null }, { key: "val_f1", valKey: null, valOnly: true }]);
  // 全是 null/缺失的键不算有该指标；step/epoch 不是指标。
  assert.deepEqual(sharedCurveMetrics(
    [{ epoch: 1, step: 10, loss: 2.0, f1: null }], [{ epoch: 1, step: 10, loss: 2.2, f1: null }]),
    [{ key: "loss", valKey: null }]);
  // 单条作业配对：全部数值指标成图，val_ 对照有值即配对。
  assert.deepEqual(curveMetricPairs(a), [
    { key: "loss", valKey: "val_loss" }, { key: "f1", valKey: "val_f1" }, { key: "perplexity", valKey: null }]);
  // 指标中文标签：已知走 22-6 口径，未知显示原键名，val_ 前缀按中文名加“验证”。
  assert.equal(curveMetricLabel("loss"), "Loss");
  assert.equal(curveMetricLabel("accuracy"), "准确率");
  assert.equal(curveMetricLabel("val_loss"), "验证 Loss");
  assert.equal(curveMetricLabel("val_accuracy"), "验证准确率");
  assert.equal(curveMetricLabel("macro_f1"), "Macro F1");
  assert.equal(curveMetricLabel("val_macro_f1"), "验证 Macro F1");
  assert.equal(curveMetricLabel("f1"), "f1");
  assert.equal(curveMetricLabel("val_f1"), "val_f1");
  // 只有 val_ 一侧的叠加图只画虚线、不画实线，最新值摘要只报该键。
  const html = compareChart(c, d, "val_f1", "验证 F1 对比", "作业甲", "作业乙");
  assert.ok(html.includes("验证 F1 对比") && html.includes("val_f1 0.3800"));
  const polylines = html.match(/<polyline[^>]*>/g) || [];
  assert.equal(polylines.length, 2, "两条作业各一条线");
  assert.ok(polylines.every(line => line.includes('stroke-dasharray="5 4"')), "只有 val_ 一侧时只画虚线");
});

test("对比页：共有新指标各画一张图，非共有指标不成图；无共有指标另给空态", () => {
  const jobs = [
    { id: "a", name: "作业甲", kind: "train", status: "succeeded", model_name: "分类", model_version: "v1",
      dataset_name: "数据", dataset_number: 2, device_kind: "cpu", created_at: "2026-11-30T10:00:00Z",
      started_at: "2026-11-30T10:00:00Z", finished_at: "2026-11-30T10:10:00Z", is_mock: false,
      config: { epochs: 5, seed: 42 }, result: { accuracy: 0.82, macro_f1: 0.8, loss: 0.5, samples: 100 } },
    { ...mockJob, id: "job-b", name: "作业乙", is_mock: false, result: { accuracy: 0.9, macro_f1: 0.85, loss: 0.2 },
      config: { epochs: 5, seed: 7 } },
  ];
  const ctx = { ...base, path: "/runs/compare", params: new URLSearchParams(), data: {
    jobs, config_diff: [], metrics: [{ key: "accuracy", a: 0.82, b: 0.9 }],
    curves: [[{ epoch: 1, loss: 2.0, val_loss: 2.1, accuracy: 0.5, val_accuracy: 0.48, f1: 0.4, val_f1: 0.38, perplexity: 9.1 },
              { epoch: 2, loss: 1.2, val_loss: 1.3, accuracy: 0.7, val_accuracy: 0.68, f1: 0.65, val_f1: 0.6 }],
             [{ epoch: 1, loss: 2.2, val_loss: 2.3, accuracy: 0.45, val_accuracy: 0.43, f1: 0.35, val_f1: 0.33 },
              { epoch: 2, loss: 1.5, val_loss: 1.6, accuracy: 0.65, val_accuracy: 0.62, f1: 0.6, val_f1: 0.58 }]] } };
  const html = renderResults(ctx);
  // 两条作业共有的指标为 loss、accuracy 与 f1，各画一张图；甲独有的 perplexity 不成图。
  assert.ok(html.includes("Loss 对比") && html.includes("准确率对比") && html.includes("f1 对比"));
  assert.ok(!html.includes("perplexity") && !html.includes("困惑度对比"));
  assert.ok(!html.includes("undefined") && !html.includes("NaN"));
  // 两条都有曲线但没有共有指标：不画图，给“暂无共有指标曲线”。
  const noShared = renderResults({ ...ctx, data: { jobs: [jobs[0], { ...jobs[0], id: "c", name: "作业丙" }],
    config_diff: [], metrics: [],
    curves: [[{ epoch: 1, loss: 2.0, val_loss: 2.1 }], [{ epoch: 1, accuracy: 0.5, val_accuracy: 0.48 }]] } });
  assert.ok(noShared.includes("训练曲线") && noShared.includes("暂无共有指标曲线"));
  assert.ok(!noShared.includes("Loss 对比") && !noShared.includes("准确率对比"));
});

test("详情页概况 tab：新指标同样成图，标题走中文标签；单指标时单列展示", () => {
  const events = [{ type: "metric", payload: { epoch: 1, loss: 2.0, val_loss: 2.1, accuracy: 0.5, val_accuracy: 0.48, f1: 0.4, val_f1: 0.38 } },
    { type: "metric", payload: { epoch: 2, loss: 1.2, val_loss: 1.3, accuracy: 0.7, val_accuracy: 0.68, f1: 0.65, val_f1: 0.6 } }];
  const html = renderTrainingDetail(detailCtx(realJob, events), metricChart);
  assert.ok(html.includes("训练曲线") && html.includes("训练损失") && html.includes("准确率"));
  assert.ok(html.includes("<h2>f1</h2>"), "未知指标显示原键名");
  assert.ok(!html.includes("演示曲线") && !html.includes("undefined") && !html.includes("NaN"));
  // 只有 loss 一个指标时单列展示（与 llm 任务同一版式）。
  const llmJob = { ...realJob, task_type: "llm_sft", snapshot: { task_type: "llm_sft" } };
  const llmEvents = [{ type: "metric", payload: { epoch: 1, loss: 2.0, val_loss: 2.1 } },
    { type: "metric", payload: { epoch: 2, loss: 1.2, val_loss: 1.3 } }];
  const llmHtml = renderTrainingDetail(detailCtx(llmJob, llmEvents), metricChart);
  assert.ok(llmHtml.includes("execution-single-chart") && llmHtml.includes("训练损失"));
  assert.ok(!llmHtml.includes("<h2>准确率</h2>"));
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage60-4", () => {
  assert.equal(ASSET_VERSION, "stage60-4");
});
