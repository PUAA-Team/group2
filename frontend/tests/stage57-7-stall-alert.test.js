// Stage 57-7 训练停滞提醒（57 方向第七个新功能）：运行中训练作业超过
// 30 分钟无指标进展时，后端 job_view / job_summaries 补 stall 字段，
// 前端在作业列表行、训练详情页与工作台最近训练行给提示（chip + 横幅）。
// 进展口径为最新 metric 事件（与 57-2 训练曲线同一口径），无指标事件时
// 回落执行开始时间，再无执行记录时回落作业创建时间；不编造。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { idleText, stallBanner, stallChip } from "../live/components.js";
import { ASSET_VERSION } from "../live/ui/version.js";
import { renderWorkflow } from "../live/workflows.js";
import { renderTrainingDetail } from "../live/job-detail.js";
import { renderHome } from "../live/pages/overview.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const tokensCss = readFileSync(join(root, "live", "ui", "tokens.css"), "utf8");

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

const stalledJob = { id: "j1", name: "停滞的训练", task_type: "text_classification", status: "running",
  device_kind: "cuda", result: {}, model_name: "模型B", dataset_name: "数据A", dataset_number: 2,
  created_at: "2026-12-01T00:00:00Z", started_at: "2026-12-01T00:00:00Z",
  stall: { stalled: true, last_progress_at: "2026-12-01T06:00:00Z", idle_seconds: 2400 } };
const freshJob = { ...stalledJob, id: "j2", name: "正常的训练",
  stall: { stalled: false, last_progress_at: "2026-12-01T06:55:00Z", idle_seconds: 300 } };

test("idleText：秒/分钟/小时三档，不带秒", () => {
  assert.equal(idleText(45), "45秒");
  assert.equal(idleText(2400), "40分钟");
  assert.equal(idleText(3600), "1小时");
  assert.equal(idleText(3900), "1小时5分钟");
  assert.equal(idleText(null), "0秒");
});

test("stallChip / stallBanner：只在 stalled 时输出，文案带时长与最近进展", () => {
  assert.equal(stallChip({ stall: null }), "");
  assert.equal(stallChip(freshJob), "");
  assert.equal(stallBanner({ stall: null }), "");
  assert.equal(stallBanner(freshJob), "");
  const chip = stallChip(stalledJob);
  assert.ok(chip.includes('class="ds-stall"') && chip.includes("已停滞约 40分钟"), "chip 应给停滞时长");
  assert.ok(chip.includes("最近一次指标进展："), "chip 悬停应给最近进展时间");
  const banner = stallBanner(stalledJob);
  assert.ok(banner.includes('class="notice notice-warning"') && banner.includes('role="alert"'), "横幅应走警告 notice");
  assert.ok(banner.includes("已停滞约 40分钟") && banner.includes("最近一次指标进展在"), "横幅应给时长与最近进展");
  assert.ok(banner.includes("停止作业并重跑"), "横幅应给处置提示");
});

test("作业列表行：停滞的运行中作业给 chip，未停滞与已完成不给", () => {
  const ctx = { ...base, path: "/runs",
    data: { data: [stalledJob, freshJob, { ...stalledJob, id: "j3", name: "已完成", status: "succeeded", stall: null }],
      pagination, projects: [], failureSummary: null } };
  const html = check(renderWorkflow(ctx), "作业列表行");
  assert.equal((html.match(/ds-stall/g) || []).length, 1, "只有停滞行应有 chip");
  assert.ok(html.includes("已停滞约 40分钟"), "停滞行应显示时长");
  assert.ok(tokensCss.includes(".ds-stall{display:inline-flex"), "停滞 chip 应有样式规则");
  assert.ok(tokensCss.includes("background:var(--amber-light)"), "停滞 chip 应走琥珀底色");
});

test("训练详情页：停滞作业在 hero 下方给警告横幅，未停滞不给", () => {
  const job = { ...stalledJob, kind: "train", config: { epochs: 10, batch_size: 8, learning_rate: 0.01, validation_ratio: 0.2, seed: 42 },
    snapshot: { task_type: "text_classification" }, model_version_id: "mv1", dataset_version_id: "dv1",
    execution: { started_at: "2026-12-01T00:00:00Z" } };
  const ctx = { ...base, params: new URLSearchParams(), data: { item: job, events: [],
    options: { models: [{ id: "mv1", name: "模型B", version: "v1" }], datasets: [{ id: "dv1", name: "数据A", number: 2 }] } } };
  const html = check(renderTrainingDetail(ctx, () => ""), "训练详情停滞横幅");
  assert.ok(html.includes('class="notice notice-warning"') && html.includes("已停滞约 40分钟"), "详情页应有停滞横幅");
  assert.ok(html.indexOf("notice-warning") < html.indexOf("执行信息"), "横幅应在概况内容之前");
  const fresh = check(renderTrainingDetail({ ...ctx, data: { ...ctx.data, item: { ...job, ...freshJob, kind: "train" } } }, () => ""), "未停滞详情");
  assert.ok(!fresh.includes("notice-warning") && !fresh.includes("已停滞"), "未停滞作业不应有横幅");
});

test("工作台最近训练行：停滞作业同样给 chip", () => {
  const ctx = { ...base, data: { counts: { jobs: 2, active: 1, failed: 0 }, nodes: null, pending_items: [],
    recent_jobs: [stalledJob, freshJob], activity: [] } };
  const html = check(renderHome(ctx), "工作台最近训练");
  assert.equal((html.match(/ds-stall/g) || []).length, 1, "只有停滞行应有 chip");
  assert.ok(html.includes("已停滞约 40分钟"), "工作台停滞行应显示时长");
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage57-10", () => {
  assert.equal(ASSET_VERSION, "stage57-10");
});
