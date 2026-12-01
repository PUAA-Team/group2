// Stage 57-9 停滞提醒覆盖评估作业与准备中状态（57-7 残留）：
// 后端 stall_info 的 kind 口径扩到训练 + 评估，状态扩到运行中 + 准备中；
// 详情页横幅文案按 kind 区分（“该训练/评估已停滞…”），列表 chip 不变。
// 评估详情走 workflows.js 的 detail()（非 renderTrainingDetail），横幅
// 同样加在 hero 下方、排队原因横幅之后；准备中作业以后备口径判定。
import test from "node:test";
import assert from "node:assert/strict";
import { stallBanner, stallChip } from "../live/components.js";
import { ASSET_VERSION } from "../live/ui/version.js";
import { renderWorkflow } from "../live/workflows.js";
import { renderTrainingDetail } from "../live/job-detail.js";

const workspace = { id: "wsp_1", name: "研发组" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "", groups: [],
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true } },
  access: { actions: ["models.read", "models.write", "datasets.read", "datasets.write", "training.read", "training.write",
    "services.write", "services.invoke", "assistants.use", "resources.read", "resources.manage"], quota: {}, role: "admin" },
  templates: [] };
const pagination = { total: 1, page: 1, page_size: 20 };

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

const stall = { stalled: true, last_progress_at: "2026-12-01T06:00:00Z", idle_seconds: 2400 };
const freshStall = { stalled: false, last_progress_at: "2026-12-01T06:55:00Z", idle_seconds: 300 };
const config = { epochs: 10, batch_size: 8, learning_rate: 0.01, validation_ratio: 0.2, seed: 42 };
const stalledEval = { id: "e1", name: "停滞的评估", kind: "evaluate", task_type: "text_classification",
  status: "running", device_kind: "cuda", result: {}, model_name: "模型B", dataset_name: "数据A",
  dataset_number: 2, created_at: "2026-12-01T00:00:00Z", started_at: "2026-12-01T00:00:00Z", stall };
const freshEval = { ...stalledEval, id: "e2", name: "正常的评估", stall: freshStall };
const stalledPreparing = { id: "p1", name: "准备中的训练", kind: "train", task_type: "text_classification",
  status: "preparing", device_kind: "cuda", result: {}, model_name: "模型B", dataset_name: "数据A",
  dataset_number: 2, created_at: "2026-12-01T00:00:00Z", started_at: "2026-12-01T00:00:00Z", stall };

test("stallBanner：文案按 kind 区分，列表 chip 不变", () => {
  assert.equal(stallBanner({ stall: null }), "");
  assert.equal(stallBanner({ kind: "train", stall: freshStall }), "");
  assert.equal(stallBanner({ kind: "evaluate", stall: freshStall }), "");
  const trainBanner = stallBanner({ kind: "train", stall });
  assert.ok(trainBanner.includes("该训练已停滞约 40分钟"), "训练横幅应用“该训练”");
  assert.ok(!trainBanner.includes("该评估"), "训练横幅不应提评估");
  const evalBanner = stallBanner(stalledEval);
  assert.ok(evalBanner.includes("该评估已停滞约 40分钟"), "评估横幅应用“该评估”");
  assert.ok(!evalBanner.includes("该训练"), "评估横幅不应提训练");
  assert.ok(evalBanner.includes("停止作业并重跑"), "评估横幅同样给处置提示");
  // 列表 chip 不带 kind：训练与评估停滞行文案一致。
  assert.equal(stallChip(stalledEval), stallChip({ kind: "train", stall }));
  assert.ok(stallChip(stalledEval).includes("已停滞约 40分钟"));
  assert.ok(!stallChip(stalledEval).includes("评估") && !stallChip(stalledEval).includes("训练"));
});

test("评估详情页：停滞评估在 hero 下方给“该评估”横幅，未停滞不给", () => {
  const job = { ...stalledEval, config, snapshot: { task_type: "text_classification" },
    model_version_id: "mv1", dataset_version_id: "dv1",
    execution: { started_at: "2026-12-01T00:00:00Z" } };
  const ctx = { ...base, path: "/evaluation", data: { item: job, events: [],
    options: { models: [{ id: "mv1", name: "模型B", version: "v1" }], datasets: [{ id: "dv1", name: "数据A", number: 2 }] } } };
  const html = check(renderWorkflow(ctx), "评估详情停滞横幅");
  assert.ok(html.includes('class="notice notice-warning"') && html.includes("该评估已停滞约 40分钟"), "评估详情页应有停滞横幅");
  assert.ok(html.indexOf("notice-warning") < html.indexOf("运行日志"), "横幅应在运行日志之前");
  const fresh = check(renderWorkflow({ ...ctx, data: { ...ctx.data, item: { ...job, ...freshEval } } }), "未停滞评估详情");
  assert.ok(!fresh.includes("notice-warning") && !fresh.includes("已停滞"), "未停滞评估不应有横幅");
});

test("准备中训练详情页：停滞作业同样给“该训练”横幅", () => {
  const job = { ...stalledPreparing, config, snapshot: { task_type: "text_classification" },
    model_version_id: "mv1", dataset_version_id: "dv1",
    execution: { started_at: "2026-12-01T00:00:00Z" } };
  const ctx = { ...base, params: new URLSearchParams(), data: { item: job, events: [],
    options: { models: [{ id: "mv1", name: "模型B", version: "v1" }], datasets: [{ id: "dv1", name: "数据A", number: 2 }] } } };
  const html = check(renderTrainingDetail(ctx, () => ""), "准备中训练详情停滞横幅");
  assert.ok(html.includes('class="notice notice-warning"') && html.includes("该训练已停滞约 40分钟"), "准备中训练详情页应有停滞横幅");
});

test("评估列表行：停滞的运行中评估给 chip，未停滞不给", () => {
  const ctx = { ...base, path: "/evaluation",
    data: { data: [stalledEval, freshEval], pagination, projects: [], failureSummary: null } };
  const html = check(renderWorkflow(ctx), "评估列表行");
  assert.equal((html.match(/ds-stall/g) || []).length, 1, "只有停滞行应有 chip");
  assert.ok(html.includes("已停滞约 40分钟"), "停滞行应显示时长");
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage57-10", () => {
  assert.equal(ASSET_VERSION, "stage57-10");
});
