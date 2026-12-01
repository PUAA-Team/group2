// Stage 57-2 训练曲线图：对比页双作业叠加曲线、详情页概况 tab 曲线、
// mock 作业无指标事件时走确定性曲线（与 worker mock_curve 同形状）。
import test from "node:test";
import assert from "node:assert/strict";
import { compareChart, mockCurveEvents, mockCurvePoints } from "../live/training-curves.js";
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

test("mock 确定性曲线：同一作业每次一致、loss 单调降、accuracy 单调升", () => {
  const first = mockCurvePoints(mockJob), second = mockCurvePoints(mockJob);
  assert.deepEqual(first, second);
  assert.equal(first.length, 5);
  assert.deepEqual(first.map(point => point.epoch), [1, 2, 3, 4, 5]);
  for (let i = 1; i < first.length; i++) {
    assert.ok(first[i].loss < first[i - 1].loss, "loss 应单调下降");
    assert.ok(first[i].accuracy > first[i - 1].accuracy, "accuracy 应单调上升");
  }
  assert.ok(first.every(point => point.val_loss > point.loss && point.val_accuracy < point.accuracy));
  // 不同 seed 抖动不同；mockCurveEvents 包成 metric 事件，可直接喂给 metricChart。
  const other = mockCurvePoints({ ...mockJob, config: { ...mockJob.config, seed: 7 } });
  assert.ok(other.some((point, i) => point.loss !== first[i].loss));
  assert.deepEqual(mockCurveEvents(mockJob).map(event => event.type), ["metric", "metric", "metric", "metric", "metric"]);
});

test("mock 确定性曲线：只给已完成的 mock 作业补曲线", () => {
  assert.deepEqual(mockCurvePoints(realJob), [], "真实作业不补曲线");
  assert.deepEqual(mockCurvePoints({ ...mockJob, status: "running" }), [], "运行中不补全曲线");
  assert.deepEqual(mockCurvePoints({ ...mockJob, status: "failed" }), [], "失败作业不补曲线");
  assert.deepEqual(mockCurvePoints({ ...mockJob, config: {} }), [], "无 epochs 不补曲线");
});

test("对比叠加图：双作业同图、实线训练虚线验证、最新值摘要、空态", () => {
  const a = [{ epoch: 1, loss: 2.0, val_loss: 2.1, accuracy: 0.5, val_accuracy: 0.48 }, { epoch: 2, loss: 1.2, val_loss: 1.3, accuracy: 0.7, val_accuracy: 0.68 }];
  const b = [{ epoch: 1, loss: 2.2, val_loss: 2.3, accuracy: 0.45, val_accuracy: 0.43 }, { epoch: 2, loss: 1.5, val_loss: 1.6, accuracy: 0.65, val_accuracy: 0.62 }];
  const html = compareChart(a, b, "loss", "Loss 对比", "作业甲", "作业乙");
  assert.ok(html.includes("Loss 对比") && html.includes("作业甲") && html.includes("作业乙"));
  assert.ok(html.includes('stroke="#176bc1"') && html.includes('stroke="#198a71"'), "两条作业应为蓝绿两色");
  assert.ok(html.includes('stroke-dasharray="5 4"'), "验证值应为虚线");
  assert.ok(html.includes("作业甲（Epoch 2）：loss 1.2000 · val_loss 1.3000"));
  assert.ok(html.includes("作业乙（Epoch 2）：loss 1.5000 · val_loss 1.6000"));
  assert.ok(!html.includes("暂无指标") && !html.includes("undefined") && !html.includes("NaN"));
  // 一条作业无数据时仍渲染另一条；两条都无数据时给空态。
  assert.ok(compareChart(a, [], "loss", "Loss 对比", "作业甲", "作业乙").includes("作业甲"));
  assert.ok(compareChart([], [], "loss", "Loss 对比", "作业甲", "作业乙").includes("暂无指标"));
});

test("对比页：训练曲线卡片叠加两条作业，mock 无事件走确定性曲线并标注", () => {
  const jobs = [
    { id: "a", name: "作业甲", kind: "train", status: "succeeded", model_name: "分类", model_version: "v1",
      dataset_name: "数据", dataset_number: 2, device_kind: "cpu", created_at: "2026-11-30T10:00:00Z",
      started_at: "2026-11-30T10:00:00Z", finished_at: "2026-11-30T10:10:00Z", is_mock: false,
      config: { epochs: 5, seed: 42 }, result: { accuracy: 0.82, macro_f1: 0.8, loss: 0.5, samples: 100 } },
    { ...mockJob, name: "作业乙", config: { epochs: 5, seed: 42 } },
  ];
  const ctx = { ...base, path: "/runs/compare", params: new URLSearchParams(), data: {
    jobs, config_diff: [], metrics: [{ key: "accuracy", a: 0.82, b: 0.9 }],
    curves: [[{ epoch: 1, loss: 2.0, val_loss: 2.1, accuracy: 0.5, val_accuracy: 0.48 },
              { epoch: 2, loss: 1.2, val_loss: 1.3, accuracy: 0.7, val_accuracy: 0.68 }], []] } };
  const html = renderResults(ctx);
  assert.ok(html.includes("训练曲线") && html.includes("Loss 对比") && html.includes("准确率对比"));
  assert.ok(html.includes("作业甲") && html.includes("作业乙"));
  // 乙无真实事件：确定性曲线渲染并标注“演示曲线”。
  assert.ok(html.includes("演示曲线") && html.includes("作业乙（演示曲线）"));
  assert.ok(!html.includes("undefined") && !html.includes("NaN"));
  // 两条都无曲线且非 mock：只给空态，不编造。
  const empty = renderResults({ ...ctx, data: { jobs: [jobs[0], { ...jobs[0], id: "c", name: "作业丙" }],
    config_diff: [], metrics: [], curves: [[], []] } });
  assert.ok(empty.includes("训练曲线") && empty.includes("暂无指标曲线"));
});

test("详情页概况 tab：有指标事件时给训练曲线；无事件的草稿不占位", () => {
  const events = [{ type: "metric", payload: { epoch: 1, loss: 2.0, val_loss: 2.1, accuracy: 0.5, val_accuracy: 0.48 } },
    { type: "metric", payload: { epoch: 2, loss: 1.2, val_loss: 1.3, accuracy: 0.7, val_accuracy: 0.68 } }];
  const html = renderTrainingDetail(detailCtx(realJob, events), metricChart);
  assert.ok(html.includes("训练曲线") && html.includes("训练损失") && html.includes("准确率"));
  assert.ok(!html.includes("演示曲线"));
  const draft = renderTrainingDetail(detailCtx({ ...realJob, status: "draft", config: { epochs: 5 } }, []), metricChart);
  assert.ok(!draft.includes("训练曲线"), "草稿无事件时不渲染曲线分区");
});

test("详情页指标 tab：mock 已完成无事件走确定性曲线；真实作业无事件仍暂无指标", () => {
  const mockHtml = renderTrainingDetail(detailCtx(mockJob, [], "metrics"), metricChart);
  assert.ok(mockHtml.includes("训练损失") && mockHtml.includes("演示曲线"));
  assert.ok(!mockHtml.includes("暂无指标") && !mockHtml.includes("指标明细"), "确定性曲线不配指标明细表");
  const realHtml = renderTrainingDetail(detailCtx(realJob, [], "metrics"), metricChart);
  assert.ok(realHtml.includes("暂无指标") && !realHtml.includes("演示曲线"));
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage57-10", () => {
  assert.equal(ASSET_VERSION, "stage57-10");
});
