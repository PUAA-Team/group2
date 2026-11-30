// Stage 58-3 作业列表与详情大改（58 方向二次重做第三阶段）：
// 列表十二列表格改为行列表（状态点 + 名称 + 元数据行 + 右侧指标区），
// 失败分组条由 sectionCard 横向平铺卡片改为无框 chip 行，详情页头
// dsMetaGrid 改为 dsJobHero（状态徽标 + 事实行 + 右侧大数字），训练详情
// 概况双栏卡片改为单列纵向分区（执行信息定义列表 + 训练参数两列表），
// 向导表单面板改为无框区块；筛选/链接/高亮/计数/空态/mock 徽标口径不变。
// 58 铁律：每处改动与旧版有肉眼可见的版式差别（布局结构、信息层级、
// 密度、留白至少两项明显不同），只做卡片重排、只调行高字号不算完成。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { dsJobHero } from "../live/components.js";
import { failureSummaryStrip, renderWorkflow } from "../live/workflows.js";
import { renderTrainingDetail } from "../live/job-detail.js";
import { ensureDraft, renderWizard } from "../live/training-wizard.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const tokensCss = readFileSync(join(root, "live", "ui", "tokens.css"), "utf8");

const workspace = { id: "wsp_1", name: "研发组" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "", groups: [],
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true } },
  access: { actions: ["models.read", "models.write", "datasets.read", "datasets.write", "training.read", "training.write",
    "services.write", "services.invoke", "assistants.use", "resources.read", "resources.manage"], quota: {}, role: "admin" },
  templates: [] };
const pagination = { total: 3, page: 1, page_size: 20 };
const XSS = "<script>alert(1)</script>";

function jobsCtx(overrides = {}) {
  return { ...base, path: "/runs", ...overrides,
    data: { data: [
      { id: "j1", name: "已完成任务", task_type: "text_classification", status: "succeeded", device_kind: "cpu",
        result: { accuracy: 0.9, macro_f1: 0.85, validation_loss: 0.5 }, model_name: "模型A", dataset_name: "数据A", dataset_number: 2,
        created_at: "2026-11-27T00:00:00Z", started_at: "2026-11-27T00:00:00Z", finished_at: "2026-11-27T01:00:00Z" },
      { id: "j2", name: "运行中任务", task_type: "text_classification", status: "running", device_kind: "cuda",
        result: {}, model_name: "模型B", dataset_name: null, dataset_number: null,
        created_at: "2026-11-27T00:00:00Z", started_at: "2026-11-27T00:00:00Z" },
      { id: "j3", name: "失败任务", task_type: "text_classification", status: "failed", device_kind: "cpu",
        result: {}, model_name: "模型A", dataset_name: "数据A", dataset_number: 1,
        created_at: "2026-11-27T00:00:00Z", started_at: "2026-11-27T00:00:00Z", finished_at: "2026-11-27T00:30:00Z" },
    ], pagination, projects: [], failureSummary: null, ...(overrides.data || {}) } };
}

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("dsJobHero：左侧状态徽标 + 事实行，右侧关键数字，标签转义、值原样输出", () => {
  const html = dsJobHero('<span class="badge">已完成</span>', "文本分类 · 模型A / v1", [["准确率", "90.0%"], ["Macro F1", "0.850"]]);
  assert.ok(html.includes('<section class="ds-job-hero">'), "应渲染 hero 带");
  assert.ok(html.includes('<span class="badge">已完成</span>'), "状态徽标应原样输出");
  assert.ok(html.includes("文本分类 · 模型A / v1"), "事实行应原样输出");
  assert.ok(html.includes("<strong>90.0%</strong>") && html.includes("<span>准确率</span>"), "右侧应给大数字 + 弱化标签");
  assert.ok(dsJobHero("状态", "事实", []).includes("ds-job-hero-main") && !dsJobHero("状态", "事实", []).includes("ds-job-hero-numbers"), "无数字时不应渲染数字区");
  assert.ok(dsJobHero("状态", "<b>事实</b>").includes("<b>事实</b>"), "事实行按受信任 HTML 原样输出（调用方负责转义，见详情页断言）");
  assert.ok(dsJobHero("状态", "", [["<b>", "1"]]).includes("&lt;b&gt;"), "数字标签应转义");
  assert.ok(tokensCss.includes(".ds-job-hero{display:flex;justify-content:space-between"), "hero 应为左右分栏横带");
  assert.ok(tokensCss.includes(".ds-job-hero-numbers strong{font-size:28px"), "关键数字应为 28px 大数字");
});

test("作业列表行：状态点按状态着色，元数据行 + 右侧指标区，运行中行无指标数", () => {
  const html = check(renderWorkflow(jobsCtx()), "作业列表行");
  assert.ok(html.includes('<li class="ds-job-row is-ok">'), "已完成行状态点应为绿色");
  assert.ok(html.includes('<li class="ds-job-row is-running">'), "运行中行状态点应为主色");
  assert.ok(html.includes('<li class="ds-job-row is-bad">'), "失败行状态点应为红色");
  assert.ok(html.includes("文本分类 · 模型A · 数据A / v2 · CPU"), "已完成行元数据行应含任务类型 · 模型 · 数据集 · 设备");
  assert.ok(html.includes("文本分类 · 模型B · — · GPU"), "缺数据集的行元数据行应显示“—”");
  assert.ok(html.includes('<div class="ds-job-row-metrics">'), "已完成行右侧应有指标区");
  assert.equal(html.split("ds-job-row-metrics").length - 1, 1, "只有已完成行有指标区，运行中/失败行不应有");
  assert.ok(html.includes("准确率 <strong>90.0%</strong>") && html.includes("Loss <strong>0.5000</strong>"), "指标区应给准确率/F1/Loss 三数");
  assert.ok(html.includes('data-status="运行中"') && html.includes('data-status="已完成"') && html.includes('data-status="失败"'), "每行右侧应保留状态徽标");
  assert.ok(html.includes("1小时0分") && html.includes("30分0秒") && html.includes("进行中 "), "三行耗时应分别为总耗时/总耗时/进行中");
  assert.ok(!html.includes("<table"), "列表不再用表格");
});

test("作业列表行：mock 徽标仍紧跟名称链接之后，评估列表复选框与对比条同口径", () => {
  const mockJob = { id: "jm", name: "演示训练", task_type: "text_classification", status: "succeeded", device_kind: "cpu",
    is_mock: true, result: { mock: true, accuracy: 0.9 }, model_name: "模型A", dataset_name: "数据A", dataset_number: 2,
    created_at: "2026-11-27T00:00:00Z" };
  const html = check(renderWorkflow(jobsCtx({ data: { data: [mockJob], pagination: { total: 1, page: 1, page_size: 20 } } })), "mock 行");
  assert.ok(html.includes('演示训练</a></span><span class="badge badge-muted" data-status="演示数据"'), "mock 徽标应在名称链接之后");
  const evaluate = check(renderWorkflow(jobsCtx({ path: "/evaluation",
    data: { data: [{ ...mockJob, kind: "evaluate" }, { id: "j9", name: "未完成评估", task_type: "text_classification", status: "running", device_kind: "cpu", result: {}, model_name: "模型A", dataset_name: "数据A", dataset_number: 1, created_at: "2026-11-27T00:00:00Z" }], pagination: { total: 2, page: 1, page_size: 20 } } })), "评估列表");
  assert.ok(evaluate.includes('<form data-form="evaluation-compare">'), "评估列表仍应包对比表单");
  assert.ok(evaluate.includes('<div class="ds-job-compare-bar">') && evaluate.includes("对比所选评估"), "对比按钮应进对比条并带说明");
  assert.ok(evaluate.includes('name="ids" value="jm"') && !evaluate.includes('value="jm" disabled'), "已完成评估复选框应可选");
  assert.ok(evaluate.includes('name="ids" value="j9"') && evaluate.includes('value="j9" aria-label="选择 未完成评估" disabled'), "未完成评估复选框应禁用");
});

test("失败原因分组条：chip 行结构，标题行计数与“仅失败任务”入口在 chips 之前", () => {
  const summary = { total_failed: 3, real_failed: 2, groups: [
    { error_type: "out_of_memory", error_label: "显存不足", count: 2,
      first_seen_at: "2026-11-12T10:00:00Z", last_seen_at: "2026-11-12T10:00:00Z",
      latest_job_id: "j1", latest_job_name: "x", latest_error: "CUDA out of memory" },
  ], mock_group: { error_type: "mock", error_label: "演示数据", count: 1,
    first_seen_at: "2026-11-10T10:00:00Z", last_seen_at: "2026-11-11T10:00:00Z",
    latest_job_id: "j2", latest_job_name: "y", latest_error: "执行超时" } };
  const html = check(failureSummaryStrip({ path: "/runs", params: new URLSearchParams("failure_type=out_of_memory"), data: { failureSummary: summary } }), "失败 chip 行");
  assert.ok(!html.includes("ds-section-card") && !html.includes("console-summary"), "分组条不再进卡片、不再用旧统计条结构");
  assert.ok(html.includes('<div class="ds-failure-chips-head"><h2>失败原因</h2>'), "标题行应有失败原因标题");
  assert.ok(html.includes("3 个失败任务（其中真实 2 个）"), "有 mock 失败时计数应区分真实数");
  assert.ok(html.includes("仅失败任务"), "已选类型时应出现回到仅失败筛选的入口");
  assert.ok(html.includes('class="is-active" aria-current="true"'), "已选分组 chip 应高亮");
  assert.ok(html.includes("演示数据") && html.includes("1 次"), "mock 组应作为 chip 出现");
  assert.ok(html.indexOf("仅失败任务") < html.indexOf('<div class="ds-failure-chips-list"'), "入口应在标题行、chips 列表之前");
  assert.ok(tokensCss.includes(".ds-failure-chips-list>a{display:inline-flex"), "chip 应为一行内联胶囊");
  assert.ok(tokensCss.includes(".ds-failure-chips-list>a{") && tokensCss.includes("border-radius:999px"), "chip 应为胶囊形态");
});

test("训练详情 hero：已完成给三数、运行中给已用时长，概况为定义列表 + 参数表", () => {
  const job = { id: "j1", name: "训练任务", kind: "train", status: "succeeded", task_type: "text_classification",
    model_version_id: "mv1", dataset_version_id: "dv1", config: { epochs: 2, batch_size: 8, learning_rate: 0.01, validation_ratio: 0.2, seed: 42 },
    snapshot: { task_type: "text_classification" }, result: { accuracy: 0.9, macro_f1: 0.85, validation_loss: 0.5,
      training_samples: 100, validation_samples: 20, labels: ["甲", "乙"], confusion_matrix: [[8, 1], [2, 9]] },
    created_at: "2026-11-27T00:00:00Z", started_at: "2026-11-27T00:00:00Z", finished_at: "2026-11-27T01:00:00Z",
    execution: { started_at: "2026-11-27T00:00:00Z", finished_at: "2026-11-27T01:00:00Z" },
    output_model_version_id: "mv2", artifact_sha256: "abc", artifact_bytes: 2048 };
  const ctx = { ...base, params: new URLSearchParams(), data: { item: job,
    events: [{ type: "metric", payload: { epoch: 1, loss: 0.5, val_loss: 0.4, accuracy: 0.8, val_accuracy: 0.82 } },
      { type: "log", payload: { message: "epoch 1 done" } }],
    options: { models: [{ id: "mv1", name: "模型A", version: "v1" }], datasets: [{ id: "dv1", name: "数据A", number: 2 }] } } };
  const html = check(renderTrainingDetail(ctx, () => ""), "训练详情 hero 与概况");
  assert.ok(html.includes('<section class="ds-job-hero">'), "标签页下方应有 hero 带");
  assert.ok(html.includes("已完成") && html.includes("文本分类 · 模型A / v1 · 数据A / v2 · CPU"), "hero 应有状态徽标与事实行");
  assert.ok(html.includes("<strong>90.0%</strong>") && html.includes("<strong>0.850</strong>"), "已完成 hero 右侧应给准确率/F1 大数字");
  assert.ok(html.includes('<dl class="ds-def-list">'), "执行信息应走定义列表");
  assert.ok(html.includes("<dt>已用时长</dt>") && html.includes("<dt>当前进度</dt>"), "定义列表应含已用时长与当前进度");
  assert.ok(html.includes("<dt>结束时间</dt>") && html.includes("1小时0分"), "定义列表应含结束时间与已用时长值");
  assert.ok(html.includes("<th>参数</th>") && html.includes("Epochs") && html.includes("<td>2</td>"), "训练参数应走两列无框表");
  assert.ok(!html.includes("console-detail-grid"), "概况不再用双栏网格");
  const running = check(renderTrainingDetail({ ...ctx, data: { ...ctx.data, item: { ...job, status: "running", result: {}, output_model_version_id: null, artifact_sha256: null, execution: { started_at: "2026-11-27T00:00:00Z" } } } }, () => ""), "运行中详情 hero");
  assert.ok(running.includes("运行中") && running.includes("已用时长"), "运行中 hero 右侧应给已用时长");
  assert.ok(!running.includes("<strong>90.0%</strong>"), "运行中 hero 不应给准确率大数字");
});

test("评估/服务详情 hero：服务输出方式与标签进事实行，运行日志仍在 hero 之后", () => {
  const job = { id: "s1", name: "短信服务", kind: "service", status: "ready", task_type: "llm_sft",
    model_version_id: "mv1", dataset_version_id: null, config: { inference: { mode: "label", labels: ["ham", "spam"] } },
    snapshot: { task_type: "llm_sft", trainer_id: "qwen-lora-v1" }, result: {}, created_at: "2026-11-27T00:00:00Z" };
  const ctx = { ...base, path: "/runs", data: { item: job, events: [],
    options: { models: [{ id: "mv1", name: "Qwen", version: "v1", trainer_id: "qwen-lora-v1" }], datasets: [] },
    callHistory: { data: [], pagination: null }, callStatistics: {} } };
  const html = check(renderWorkflow(ctx), "服务详情 hero");
  assert.ok(html.includes('<section class="ds-job-hero">'), "服务详情页头下应有 hero 带");
  assert.ok(html.includes("输出方式：标签分类") && html.includes("输出标签：ham / spam"), "服务输出方式与标签应进 hero 事实行");
  assert.ok(html.indexOf("ds-job-hero") < html.indexOf("<h2>运行日志</h2>"), "hero 应在运行日志之前");
  assert.ok(!html.includes("ds-job-hero-numbers"), "未完成服务 hero 不应有数字区");
});

test("训练向导：表单面板无框，标题行下有分隔线，核对页仍走元数据网格", () => {
  const ctx = { workspace, params: new URLSearchParams(), access: { actions: ["training.write", "datasets.write"] },
    data: { options: { models: [{ id: "m1", name: "文本模型", version: "v1", task_type: "text_classification", trainer_id: "text-classifier-v1" }],
      datasets: [{ id: "d1", dataset_id: "data1", name: "文本数据", task_type: "text_classification", number: 1, sample_count: 20 }] },
      projects: [], nodes: [], parameterTemplates: [] } };
  const draft = ensureDraft(ctx);
  draft.values.name = "真实任务"; draft.values.dataset_version_id = "d1"; draft.step = 2;
  const html = check(renderWizard(ctx), "训练向导第 3 步");
  assert.ok(html.includes('<div class="ds-wizard-panel">'), "表单面板应包无框区块");
  assert.ok(!html.includes('<section class="card ds-section-card">'), "向导表单面板不再套卡片");
  draft.step = 3;
  const review = check(renderWizard(ctx), "训练向导核对页");
  assert.ok(review.includes('<dl class="ds-meta-grid">'), "核对页仍走元数据网格");
});

test("三档宽度：行列表/hero/定义列表/chips 在窄屏下换行或收紧", () => {
  assert.ok(tokensCss.includes("@media(max-width:767px){") && tokensCss.includes(".ds-job-row{flex-wrap:wrap}"), "窄屏下行列表应换行、右侧区另起一行");
  assert.ok(tokensCss.includes(".ds-job-row-side{flex-basis:100%"), "窄屏下行右侧区应占满整行");
  assert.ok(tokensCss.includes(".ds-job-hero{flex-direction:column"), "窄屏下 hero 应改为纵向");
  assert.ok(tokensCss.includes(".ds-job-hero-numbers strong{font-size:24px}"), "窄屏下 hero 数字应缩小到 24px");
  assert.ok(tokensCss.includes(".ds-def-list>div{grid-template-columns:120px"), "窄屏下定义列表标签列应收窄到 120px");
  assert.ok(tokensCss.includes(".ds-failure-chips-list>a .live-source{max-width:180px}"), "窄屏下 chip 内最近错误省略上限应收至 180px");
  assert.ok(tokensCss.includes("@media(max-width:1279px){.ds-job-hero-numbers{gap:var(--space-4)}"), "中屏下 hero 数字间距应收紧");
});

test("58-3 新旧对比：旧结构已撤下，新结构已就位", () => {
  const html = check(renderWorkflow(jobsCtx({ data: { failureSummary: { total_failed: 1, groups: [
    { error_type: "timeout", error_label: "执行超时", count: 1, first_seen_at: "2026-11-12T10:00:00Z",
      last_seen_at: "2026-11-12T10:00:00Z", latest_job_id: "j3", latest_job_name: "x", latest_error: "执行超时" } ] } } })), "新旧对比列表");
  assert.ok(!html.includes("ds-job-list") && !html.includes("ds-failure-groups") && !html.includes("console-summary"),
    "列表页不再出现 56-3 的表格包层、失败平铺卡片与旧统计条");
  assert.ok(!tokensCss.includes(".ds-job-list .live-table") && !tokensCss.includes(".console-summary.ds-failure-groups{display:flex")
    && !tokensCss.includes(".console-detail-grid .ds-section-card{margin-bottom:0}"), "旧 CSS 规则应已随结构一并删除");
  assert.ok(html.includes("ds-job-rows") && html.includes("ds-failure-chips") && html.includes("ds-filter-bar"),
    "新结构（行列表/chip 行/筛选横条）应已就位");
  const detail = check(renderTrainingDetail({ ...base, params: new URLSearchParams(),
    data: { item: { id: "j1", name: "训练任务", kind: "train", status: "succeeded", task_type: "text_classification",
      model_version_id: "mv1", dataset_version_id: "dv1", config: { epochs: 2 }, snapshot: {},
      result: { accuracy: 0.9 }, created_at: "2026-11-27T00:00:00Z" },
      events: [], options: { models: [{ id: "mv1", name: "模型A", version: "v1" }], datasets: [{ id: "dv1", name: "数据A", number: 2 }] } } }, () => ""), "新旧对比详情");
  assert.ok(detail.includes("ds-job-hero") && detail.includes("ds-def-list"), "详情页新结构（hero/定义列表）应已就位");
  assert.ok(!detail.includes("console-detail-grid") && !detail.includes('<dl class="ds-meta-grid">'), "详情页旧结构（双栏网格/元数据网格）应已撤下");
});

test("58-3 对抗数据：作业名与失败文本含标记时转义输出，不泄露 undefined/NaN", () => {
  const html = check(renderWorkflow(jobsCtx({ data: { data: [
    { id: "jx", name: XSS, task_type: "text_classification", status: "failed", device_kind: "cpu", result: {},
      model_name: "模型A", dataset_name: null, dataset_number: null, created_at: "2026-11-27T00:00:00Z" } ] } })), "对抗作业列表");
  assert.ok(html.includes("&lt;script&gt;") && !html.includes("<script>alert"), "作业名应在标题属性与链接里转义");
  const strip = check(failureSummaryStrip({ path: "/runs", params: new URLSearchParams(),
    data: { failureSummary: { total_failed: 1, groups: [{ error_type: "unclassified", error_label: "未分类", count: 1,
      first_seen_at: "2026-11-12T10:00:00Z", last_seen_at: "2026-11-12T10:00:00Z", latest_job_id: "j1", latest_job_name: "x", latest_error: XSS }] } } }), "对抗失败 chip 行");
  assert.ok(strip.includes("&lt;script&gt;") && !strip.includes("<script>alert"), "最近错误应在 title 属性与 chip 文本里转义");
});
