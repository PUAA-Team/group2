// Stage 59-3 停滞口径覆盖 stopping 状态（57-10 残留）：
// 后端 stall_info 的状态口径扩到运行中/准备中/正在停止；前端横幅与
// chip 文案按状态区分：stopping 时横幅为“该训练/评估正在停止中已停滞约…”
// 且处置建议改为检查节点与联系管理员（不再建议“停止作业并重跑”），
// chip 为“停止中已停滞约…”；运行中/准备中作业文案不变。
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
const stoppingTrain = { id: "s1", name: "停止中卡住的训练", kind: "train", task_type: "text_classification",
  status: "stopping", device_kind: "cuda", result: {}, model_name: "模型B", dataset_name: "数据A",
  dataset_number: 2, created_at: "2026-12-01T00:00:00Z", started_at: "2026-12-01T00:00:00Z", stall };
const stoppingEval = { ...stoppingTrain, id: "s2", name: "停止中卡住的评估", kind: "evaluate", status: "stopping" };
const runningTrain = { ...stoppingTrain, id: "r1", name: "运行中停滞的训练", status: "running" };

test("stallBanner/stallChip：stopping 时文案区分，运行中文案不变", () => {
  assert.equal(stallBanner({ kind: "train", stall: freshStall }), "");
  const trainBanner = stallBanner(stoppingTrain);
  assert.ok(trainBanner.includes("该训练正在停止中已停滞约 40分钟"), "停止中训练横幅应用“正在停止中已停滞”");
  assert.ok(trainBanner.includes("联系管理员"), "停止中横幅应给联系管理员的处置建议");
  assert.ok(!trainBanner.includes("停止作业并重跑"), "停止中横幅不应再建议停止作业并重跑");
  const evalBanner = stallBanner(stoppingEval);
  assert.ok(evalBanner.includes("该评估正在停止中已停滞约 40分钟"), "停止中评估横幅应用“该评估”");
  assert.ok(!evalBanner.includes("该训练"), "停止中评估横幅不应提训练");
  // 运行中作业横幅仍为旧文案。
  const runningBanner = stallBanner(runningTrain);
  assert.ok(runningBanner.includes("该训练已停滞约 40分钟"), "运行中训练横幅仍为旧文案");
  assert.ok(runningBanner.includes("停止作业并重跑"), "运行中横幅仍给停止并重跑的处置建议");
  assert.ok(!runningBanner.includes("正在停止中"), "运行中横幅不应提正在停止");
  // chip：stopping 时为“停止中已停滞”，运行中仍为“已停滞”；两者均不带 kind。
  assert.ok(stallChip(stoppingTrain).includes("停止中已停滞约 40分钟"));
  assert.ok(stallChip(stoppingEval).includes("停止中已停滞约 40分钟"));
  assert.ok(stallChip(runningTrain).includes("已停滞约 40分钟"));
  assert.ok(!stallChip(runningTrain).includes("停止中"));
  assert.ok(!stallChip(stoppingTrain).includes("评估") && !stallChip(stoppingTrain).includes("训练"));
});

test("停止中训练详情页与评估列表行：给 stopping 专属横幅与 chip", () => {
  const job = { ...stoppingTrain, config, snapshot: { task_type: "text_classification" },
    model_version_id: "mv1", dataset_version_id: "dv1",
    execution: { started_at: "2026-12-01T00:00:00Z" } };
  const ctx = { ...base, params: new URLSearchParams(), data: { item: job, events: [],
    options: { models: [{ id: "mv1", name: "模型B", version: "v1" }], datasets: [{ id: "dv1", name: "数据A", number: 2 }] } } };
  const html = check(renderTrainingDetail(ctx, () => ""), "停止中训练详情停滞横幅");
  assert.ok(html.includes('class="notice notice-warning"') && html.includes("该训练正在停止中已停滞约 40分钟"), "停止中训练详情页应有 stopping 横幅");
  const listCtx = { ...base, path: "/evaluation",
    data: { data: [stoppingEval, { ...stoppingEval, id: "e3", name: "停止中正常的评估", stall: freshStall }], pagination, projects: [], failureSummary: null } };
  const listHtml = check(renderWorkflow(listCtx), "停止中评估列表行");
  assert.equal((listHtml.match(/ds-stall/g) || []).length, 1, "只有停滞的停止中行应有 chip");
  assert.ok(listHtml.includes("停止中已停滞约 40分钟"), "停滞的停止中行应显示 stopping chip");
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage61-4", () => {
  assert.equal(ASSET_VERSION, "stage61-4");
});
