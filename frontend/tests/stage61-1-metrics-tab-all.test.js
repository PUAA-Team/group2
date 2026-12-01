// Stage 61-1 详情页指标 tab 按全部数值指标扩展（60-3 残留）：指标 tab
// 不再只画 loss/accuracy 两类，改为与概况 tab 同口径——该作业指标事件
// 里全部数值指标各画一张图，指标明细表同样按配对展开全部指标列。
import test from "node:test";
import assert from "node:assert/strict";
import { renderTrainingDetail } from "../live/job-detail.js";
import { metricChart } from "../live/workflows.js";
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
const detailCtx = (job, events, tab = "metrics") => ({ ...base, params: new URLSearchParams(`tab=${tab}`),
  data: { item: job, events, options: { models: [{ id: "m1", name: "文本模型", version: "v1" }], datasets: [{ id: "d1", name: "文本数据", number: 2 }] } } });

test("详情页指标 tab：新指标同样成图，指标明细表按配对展开全部指标列；与概况 tab 口径一致", () => {
  const events = [{ type: "metric", payload: { epoch: 1, loss: 2.0, val_loss: 2.1, accuracy: 0.5, val_accuracy: 0.48, f1: 0.4, val_f1: 0.38, perplexity: 9.1 } },
    { type: "metric", payload: { epoch: 2, loss: 1.2, val_loss: 1.3, accuracy: 0.7, val_accuracy: 0.68, f1: 0.65, val_f1: 0.6, perplexity: 7.2 } }];
  const html = renderTrainingDetail(detailCtx(realJob, events), metricChart);
  // 图：loss、accuracy、f1、perplexity 各一张（perplexity 只有训练键、无验证键）。
  assert.ok(html.includes("训练损失") && html.includes("准确率"));
  assert.ok(html.includes("<h2>f1</h2>"), "未知指标显示原键名");
  assert.ok(html.includes("<h2>困惑度</h2>"), "已知指标走中文标签");
  assert.ok(!html.includes("undefined") && !html.includes("NaN"));
  // 明细表：表头按配对展开，f1 列与困惑度列均有数值；缺失值仍显示横线。
  assert.ok(html.includes("指标明细") && html.includes("<th>f1</th>") && html.includes("<th>困惑度</th>"));
  assert.ok(html.includes("0.6500") && html.includes("7.2000"));
  // 与概况 tab 同口径：同一批事件下两处渲染的图标题集合一致。
  const overview = renderTrainingDetail(detailCtx(realJob, events, "overview"), metricChart);
  const titles = html => [...html.matchAll(/<h2>([^<]+)<\/h2>/g)].map(match => match[1]);
  const metricTitles = titles(html).filter(title => ["训练损失", "准确率", "f1", "困惑度"].includes(title));
  const overviewTitles = titles(overview).filter(title => ["训练损失", "准确率", "f1", "困惑度"].includes(title));
  assert.deepEqual(metricTitles, overviewTitles, "指标 tab 与概况 tab 的图标题应一致");
  // 只有 loss 一个指标时单列展示（与概况 tab 同一版式）。
  const llmJob = { ...realJob, task_type: "llm_sft", snapshot: { task_type: "llm_sft" } };
  const llmEvents = [{ type: "metric", payload: { epoch: 1, loss: 2.0, val_loss: 2.1 } },
    { type: "metric", payload: { epoch: 2, loss: 1.2, val_loss: 1.3 } }];
  const llmHtml = renderTrainingDetail(detailCtx(llmJob, llmEvents), metricChart);
  assert.ok(llmHtml.includes("execution-single-chart") && llmHtml.includes("训练损失"));
  assert.ok(!llmHtml.includes("<h2>准确率</h2>"));
});

test("详情页指标 tab：mock 作业只显示已有四键，不编造新指标", () => {
  const html = renderTrainingDetail(detailCtx(mockJob, [], "metrics"), metricChart);
  assert.ok(html.includes("训练损失") && html.includes("准确率") && html.includes("演示曲线"));
  assert.ok(!html.includes("<h2>f1</h2>") && !html.includes("困惑度"));
  assert.ok(!html.includes("暂无指标") && !html.includes("指标明细"), "确定性曲线不配指标明细表");
  // 真实作业无事件时仍保留一张“训练损失”空图，不直接空掉整个 tab。
  const realHtml = renderTrainingDetail(detailCtx(realJob, [], "metrics"), metricChart);
  assert.ok(realHtml.includes("暂无指标") && realHtml.includes("训练损失") && !realHtml.includes("演示曲线"));
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage61-5", () => {
  assert.equal(ASSET_VERSION, "stage61-5");
});
