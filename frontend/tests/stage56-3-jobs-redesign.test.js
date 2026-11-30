// Stage 56-3 作业列表与作业详情页重做：列表页头（副标题给任务总数）与
// 行密度、失败分组条进卡片、详情页头（副标题 + 元数据网格）与分段区块
// 各自进 sectionCard、评估对比/错误样本/调用记录/评估报告同口径重做、
// 向导表单面板进卡片且数值参数输入时给 inline 提示；侧边栏不动。
// 58-3 已取代其中四处：列表表格改为行列表、失败分组条改为无框 chip 行、
// 详情页头元数据网格改为 hero 带、概况双栏改为定义列表 + 参数表、向导
// 表单面板改为无框区块；以下相关断言已按 58-3 版式同步更新，口径
// （筛选/链接/高亮/计数/空态/mock 徽标）一律不变。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { dsMetaGrid, sectionCard, table, tableBare } from "../live/components.js";
import { failureSummaryStrip, renderWorkflow } from "../live/workflows.js";
import { failureSummaryCard, renderTrainingDetail, } from "../live/job-detail.js";
import { renderCallHistory, renderEvaluationReport, renderResults } from "../live/results.js";
import { ensureDraft, parameterFields, renderWizard, validateParamValue } from "../live/training-wizard.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const tokensCss = readFileSync(join(root, "live", "ui", "tokens.css"), "utf8");

const workspace = { id: "wsp_1", name: "研发组" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "", groups: [],
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true } },
  access: { actions: ["models.read", "models.write", "datasets.read", "datasets.write", "training.read", "training.write",
    "services.write", "services.invoke", "assistants.use", "resources.read", "resources.manage"], quota: {}, role: "admin" },
  templates: [] };
const pagination = { total: 2, page: 1, page_size: 20 };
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
    ], pagination, projects: [], failureSummary: null, ...(overrides.data || {}) } };
}

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

const summary = { total_failed: 3, real_failed: 3, groups: [
  { error_type: "out_of_memory", error_label: "显存不足", count: 2,
    first_seen_at: "2026-11-12T10:00:00Z", last_seen_at: "2026-11-12T10:00:00Z",
    latest_job_id: "j1", latest_job_name: "x", latest_error: "CUDA out of memory" },
], mock_group: null };

test("dsMetaGrid：标签转义、值按受信任 HTML 原样输出，四列/两列/单列断点齐全", () => {
  const html = dsMetaGrid([["状态", "<span>运行中</span>"], ["模型", "模型A / v1"]]);
  assert.ok(html.includes('<dl class="ds-meta-grid">'), "应渲染元数据网格");
  assert.ok(html.includes("<dt>状态</dt>") && html.includes("<dd><span>运行中</span></dd>"), "值应按 HTML 原样输出");
  assert.ok(dsMetaGrid([[XSS, "值"]]).includes("&lt;script&gt;") && !dsMetaGrid([[XSS, "值"]]).includes("<script>alert"), "标签应转义");
  assert.ok(tokensCss.includes(".ds-meta-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr))"), "宽屏应为四列");
  assert.ok(tokensCss.includes("@media(max-width:1279px){.ds-meta-grid{grid-template-columns:repeat(2,minmax(0,1fr))}"), "中屏应为两列");
  assert.ok(tokensCss.includes("@media(max-width:767px){.ds-meta-grid{grid-template-columns:1fr}"), "窄屏应为单列");
  assert.ok(tokensCss.includes(".ds-meta-grid dd{margin:0;font-size:var(--text-md)"), "值字号应为 text-md");
});

test("tableBare：只输出表格体不套卡片，table() 仍套卡片且输出与 card(tableBare()) 一致", () => {
  const bare = tableBare(["甲", "乙"], [["1", "2"]]);
  assert.ok(bare.includes('<div class="table-scroll"><table class="table">'), "应只输出表格体");
  assert.ok(!bare.includes("live-table") && !bare.includes("card"), "无框表格体不应套卡片");
  assert.ok(bare.includes("<th>甲</th>") && bare.includes("<td>2</td>"));
  const framed = table(["甲", "乙"], [["1", "2"]]);
  assert.ok(framed.includes('class="card live-table"') && framed.includes(bare), "table() 仍应套卡片且复用 tableBare");
  assert.ok(table(["甲"], [], "暂无记录").includes("暂无记录"), "空表仍应走 table() 的空态口径");
});

test("作业列表：页头副标题给任务总数，行列表取代十二列表格，筛选口径不变", () => {
  const html = check(renderWorkflow(jobsCtx()), "作业列表");
  assert.ok(html.includes('<div class="ds-page-header">'), "列表页头应走 dsPageHeader");
  assert.ok(html.includes('<p class="ds-page-subtitle">共 2 个训练任务</p>'), "副标题应给出任务总数");
  // 58-3：十二列表格改为行列表（状态点 + 名称 + 元数据行 + 右侧指标区），
  // 筛选行收进 .ds-filter-bar 白底横条；列结构、空态、mock 徽标口径不变。
  assert.ok(html.includes('<ul class="ds-job-rows">'), "列表应为行列表");
  assert.ok(!html.includes("<th>"), "行列表不应再用表格列");
  assert.ok(html.includes('<div class="ds-filter-bar">'), "筛选行应收进白底横条");
  assert.ok(html.includes("数据A / v2") && html.includes("进行中 "), "数据集与耗时应在行内");
  assert.ok(html.includes("90.0%") && html.includes("0.850"), "已完成作业右侧应给指标数");
  assert.ok(html.includes('data-query-filter="status"') && html.includes('data-query-filter="device_kind"'), "筛选栏应不变");
  assert.ok(tokensCss.includes(".ds-job-row{display:flex"), "行列表应有行样式");
  const noPage = check(renderWorkflow(jobsCtx({ data: { pagination: null } })), "无分页列表");
  assert.ok(!noPage.includes("ds-page-subtitle"), "无分页总数时不应渲染副标题");
});

test("失败原因分组条：无框 chip 行，分组链接与计数口径不变", () => {
  const html = check(failureSummaryStrip({ path: "/runs", params: new URLSearchParams(), data: { failureSummary: summary } }), "失败分组条");
  // 58-3：分组条由 sectionCard 里的横向平铺卡片改为无框 chip 行（标题行
  // + chips 列表），分组链接 href / 高亮 / 组合筛选口径一律不变。
  assert.ok(html.includes('<section class="ds-failure-chips">'), "分组条应为无框 chip 行");
  assert.ok(html.includes("<h2>失败原因</h2>"), "标题行应有失败原因标题");
  assert.ok(html.includes('<div class="ds-failure-chips-list" aria-label="失败原因汇总">'), "chips 列表应保留失败原因汇总标记");
  assert.ok(html.includes("显存不足") && html.includes("2 次") && html.includes("3 个失败任务"), "分组计数与总数应不变");
  assert.ok(html.includes('href="#/runs?status=failed&failure_type=out_of_memory"'), "分组链接应不变");
  assert.ok(html.indexOf("3 个失败任务") < html.indexOf('<div class="ds-failure-chips-list"'), "计数应在标题行、chips 列表之前");
  assert.ok(tokensCss.includes(".ds-failure-chips-list{display:flex;flex-wrap:wrap"), "分组应改走 chip 行");
  assert.ok(tokensCss.includes(".ds-failure-chips-list>a{display:inline-flex"), "每组应为一行内联 chip");
  assert.equal(failureSummaryStrip({ data: { failureSummary: null } }), "", "无聚合时仍不渲染");
});

test("评估/服务详情：页头事实进 hero 带，执行结果/调用测试/运行日志各自进卡片", () => {
  const job = { id: "j9", name: "评估任务", kind: "evaluate", status: "succeeded", task_type: "text_classification",
    model_version_id: "mv1", dataset_version_id: "dv1", config: { epochs: 2 }, snapshot: { task_type: "text_classification" },
    result: { accuracy: 0.9, macro_f1: 0.85, validation_loss: 0.5 }, created_at: "2026-11-27T00:00:00Z",
    output_model_version_id: "mv2", artifact_sha256: "abc" };
  const ctx = { ...base, path: "/runs", data: { item: job, events: [{ type: "log", payload: { message: "done" } }],
    options: { models: [{ id: "mv1", name: "模型A", version: "v1" }], datasets: [{ id: "dv1", name: "数据A", number: 2 }] } } };
  const html = check(renderWorkflow(ctx), "评估详情");
  // 58-3：页头副标题并入 hero 事实行（任务类型 · 模型 / 数据版本 · 设备），
  // 右侧给准确率/F1/Loss 大数字；元数据网格不再用于详情页。
  assert.ok(html.includes('<section class="ds-job-hero">'), "详情页头下应有 hero 带");
  assert.ok(html.includes("文本分类 · 模型A / v1 · 数据A / v2 · CPU"), "hero 事实行应为任务类型 · 模型 / 数据版本 · 设备");
  assert.ok(html.includes("90.0%"), "已完成作业 hero 右侧应给准确率大数字");
  assert.ok(!html.includes('<dl class="ds-meta-grid">'), "评估详情不再用元数据网格");
  assert.ok(html.includes("<h2>执行结果</h2>") && html.includes("90.0%"), "执行结果应进卡片");
  assert.ok(html.includes("下载产物") && html.includes("创建评估"), "执行结果卡头应保留操作区");
  assert.ok(html.includes("<h2>运行日志</h2>") && html.includes("done"), "运行日志应进卡片");
  const service = { ...job, kind: "service", status: "ready", result: {} };
  const serviceHtml = check(renderWorkflow({ ...ctx, data: { ...ctx.data, item: service, callHistory: { data: [], pagination: null }, callStatistics: {} } }), "服务详情");
  assert.ok(serviceHtml.includes("<h2>调用测试</h2>") && serviceHtml.includes("<h2>调用记录</h2>"), "服务详情应有调用测试与调用记录两张卡");
});

test("失败原因卡片：改走 sectionCard，徽标与标签进卡头，空失败仍返回空串", () => {
  const card = failureSummaryCard({ is_mock: true, failure: { error_type: "out_of_memory", error_label: "显存不足",
    failed_at: "2026-11-12T10:00:00Z", first_seen_at: "2026-11-10T10:00:00Z", latest_error: XSS } });
  assert.ok(card.includes('<section class="card ds-section-card">') && card.includes("<h2>失败原因</h2>"), "应进 sectionCard");
  assert.ok(card.includes("演示数据") && card.includes("显存不足"), "徽标与错误标签应进卡头");
  assert.ok(card.includes("&lt;script&gt;") && !card.includes("<script>alert"), "最近错误应转义");
  assert.equal(failureSummaryCard({}), "", "无失败时仍返回空串");
  assert.equal(failureSummaryCard({ failure: null }), "", "失败为空时仍返回空串");
});

test("训练详情：概况单列纵向分区（定义列表 + 参数表），执行结果、指标明细、运行日志、模型产物各自进卡片", () => {
  const job = { id: "j1", name: "训练任务", kind: "train", status: "succeeded", task_type: "text_classification",
    model_version_id: "mv1", dataset_version_id: "dv1", config: { epochs: 2, batch_size: 8, learning_rate: 0.01, validation_ratio: 0.2, seed: 42 },
    snapshot: { task_type: "text_classification" }, result: { accuracy: 0.9, macro_f1: 0.85, validation_loss: 0.5,
      training_samples: 100, validation_samples: 20, labels: ["甲", "乙"], confusion_matrix: [[8, 1], [2, 9]] },
    created_at: "2026-11-27T00:00:00Z", output_model_version_id: "mv2", artifact_sha256: "abc", artifact_bytes: 2048 };
  const ctx = { ...base, params: new URLSearchParams(), data: { item: job,
    events: [{ type: "metric", payload: { epoch: 1, loss: 0.5, val_loss: 0.4, accuracy: 0.8, val_accuracy: 0.82 } },
      { type: "log", payload: { message: "epoch 1 done" } }],
    options: { models: [{ id: "mv1", name: "模型A", version: "v1" }], datasets: [{ id: "dv1", name: "数据A", number: 2 }] } } };
  const overview = check(renderTrainingDetail(ctx, () => ""), "训练详情概况");
  // 58-3：页头副标题并入 hero（状态徽标 + 事实行 + 右侧大数字），概况
  // 双栏卡片网格改为单列纵向分区（执行信息定义列表 + 训练参数两列表）。
  assert.ok(overview.includes('<section class="ds-job-hero">'), "详情页头下应有 hero 带");
  assert.ok(overview.includes("文本分类 · 模型A / v1 · 数据A / v2 · CPU"), "hero 事实行应为任务类型 · 模型 / 数据版本 · 设备");
  assert.ok(!overview.includes('<p class="ds-page-subtitle">'), "副标题已并入 hero，不再单独渲染");
  assert.ok(!overview.includes('<div class="console-detail-grid">'), "概况不再用双栏网格");
  assert.ok(overview.includes('<dl class="ds-def-list">'), "执行信息应走定义列表");
  assert.ok(overview.includes("<h2>执行信息</h2>") && overview.includes("<h2>训练参数</h2>"), "两分区标题应保留");
  assert.ok(overview.includes("<th>参数</th>") && overview.includes("<th>取值</th>"), "训练参数应走两列无框表");
  assert.ok(overview.includes("<h2>执行结果</h2>") && overview.includes("90.0%"), "执行结果应进卡片");
  assert.ok(overview.includes("混淆矩阵") && overview.includes("<th>类别</th>"), "混淆矩阵应在执行结果卡内");
  assert.ok(!overview.includes('class="card live-table"'), "卡内表格不应再套卡片");
  assert.ok(tokensCss.includes(".ds-def-list>div{display:grid;grid-template-columns:160px"), "定义列表应为标签/值两列");
  const metrics = check(renderTrainingDetail({ ...ctx, params: new URLSearchParams("tab=metrics") }, () => ""), "训练详情指标");
  assert.ok(metrics.includes("<h2>指标明细</h2>"), "指标表明细应进卡片");
  const logs = check(renderTrainingDetail({ ...ctx, params: new URLSearchParams("tab=logs") }, () => ""), "训练详情日志");
  assert.ok(logs.includes("<h2>运行日志</h2>") && logs.includes("共 1 行") && logs.includes("epoch 1 done"), "日志应进卡片且保留行数统计");
  const outputs = check(renderTrainingDetail({ ...ctx, params: new URLSearchParams("tab=outputs") }, () => ""), "训练详情产物");
  assert.ok(outputs.includes("<h2>模型产物</h2>") && outputs.includes("下载产物"), "模型产物应进卡片");
});

test("评估对比与错误样本：页头 + 元数据网格，对比表/配置/混淆矩阵各自进卡片", () => {
  const ctx = { path: "/evaluation/compare", page: 1, params: new URLSearchParams(), workspace,
    access: base.access, data: { dataset: { id: "d1", name: "固定数据", number: 1 }, task_type: "text_classification", config: { epochs: 5 },
      items: [{ id: "one", name: "评估一", metrics: { accuracy: 0.9 }, model_name: "分类", model_version: "v1", model_id: "m1",
        created_at: "2026-11-27T00:00:00Z", errors_available: true, labels: ["甲", "乙"], confusion_matrix: [[8, 1], [2, 9]] },
        { id: "two", name: "评估二", metrics: { accuracy: 0.8 }, model_name: "分类", model_version: "v1", model_id: "m1",
          created_at: "2026-11-27T00:00:00Z", errors_available: false }] } };
  const html = check(renderResults(ctx), "评估对比");
  assert.ok(html.includes('<p class="ds-page-subtitle">文本分类 · 固定数据 / v1</p>'), "对比页副标题应为任务 · 数据版本");
  assert.ok(html.includes('<dl class="ds-meta-grid">'), "对比页元数据应走 dsMetaGrid");
  assert.ok(html.includes("<h2>模型对比</h2>") && html.includes("90.00%"), "对比表应进卡片");
  assert.ok(html.includes("<h2>评估配置</h2>") && html.includes("训练轮次"), "评估配置应进卡片");
  assert.ok(html.includes("<h2>评估一</h2>") && html.includes("混淆矩阵"), "混淆矩阵应按模型分卡");
  const samples = check(renderResults({ path: "/evaluation/errors/j1", page: 1, params: new URLSearchParams(), workspace,
    access: base.access, data: { job_id: "j1", supported: true, error_sample_count: 3, reported_count: 2, version_id: "dv1",
      task_type: "text_classification", samples: [{ index: 0, actual: "甲", predicted: "乙", source: { text: "样本一" } }] } }), "错误样本");
  assert.ok(samples.includes('<p class="ds-page-subtitle">共 3 条错误样本</p>'), "错误样本副标题应给总数");
  assert.ok(samples.includes('<dl class="ds-meta-grid">') && samples.includes("样本一"), "错误样本元数据与表格应保留");
});

test("调用记录与评估报告：调用记录进卡片（计数走元数据网格、表用无框体），报告卡与混淆矩阵分卡", () => {
  const calls = check(renderCallHistory({ path: "/runs/s1", page: 1, params: new URLSearchParams(), workspace,
    access: base.access, data: { callHistory: { data: [{ id: "c1", actor_name: "管理", status: "succeeded",
      created_at: "2026-11-27T00:00:00Z", completed_at: "2026-11-27T00:00:00Z", elapsed_ms: 120 }], pagination: null },
      callStatistics: { total: 1, succeeded: 1, failed: 0, pending: 0, measured_calls: 1, mean_ms: 120 } } }), "调用记录");
  assert.ok(calls.includes("<h2>调用记录</h2>") && calls.includes('data-query-filter="call_status"'), "调用记录卡头应保留状态筛选");
  assert.ok(calls.includes('<dl class="ds-meta-grid">') && calls.includes("120 ms"), "计数应走元数据网格");
  assert.ok(calls.includes("<th>请求</th>") && !calls.includes('class="card live-table"'), "卡内表格不应再套卡片");
  const report = check(renderEvaluationReport({ path: "/runs/e1", workspace, access: base.access,
    data: { evaluationSummary: { job_id: "e1", metrics: { accuracy: 0.9, macro_f1: 0.85 },
      per_class: [{ label: "甲", precision: 0.9, recall: 0.8, f1: 0.85, support: 10 }, { label: "乙", precision: 0.7, recall: 0.9, f1: 0.79, support: 10 }],
      labels: ["甲", "乙"], confusion_matrix: [[8, 1], [2, 9]] } } }), "评估报告");
  assert.ok(report.includes("<h2>评估报告</h2>") && report.includes("下载 JSON"), "评估报告应进卡片且保留下载入口");
  assert.ok(report.includes('class="live-stat-strip"'), "总体指标仍走 22-6 的数字统计条口径");
  assert.ok(report.includes("F1 最低类别：乙"), "最弱类别提示应保留");
  assert.ok(report.indexOf("评估报告") < report.indexOf("混淆矩阵"), "混淆矩阵应在报告卡之后另起区块");
});

test("训练向导：页头副标题给步骤，表单面板改为无框区块，数值参数带 inline 提示位", () => {
  const ctx = { workspace, params: new URLSearchParams(), access: { actions: ["training.write", "datasets.write"] },
    data: { options: { models: [{ id: "m1", name: "文本模型", version: "v1", task_type: "text_classification", trainer_id: "text-classifier-v1" }],
      datasets: [{ id: "d1", dataset_id: "data1", name: "文本数据", task_type: "text_classification", number: 1, sample_count: 20 }] },
      projects: [], nodes: [], parameterTemplates: [] } };
  const draft = ensureDraft(ctx);
  draft.values.name = "真实任务"; draft.values.dataset_version_id = "d1"; draft.step = 2;
  const html = check(renderWizard(ctx), "训练向导第 3 步");
  assert.ok(html.includes('<p class="ds-page-subtitle">第 3 步 / 共 4 步 · 参数与资源</p>'), "副标题应给出当前步骤");
  // 58-3：表单面板由 sectionCard 卡片改为无框区块（外包 .ds-wizard-panel，
  // 标题行下加分隔线），与 56-3 的卡片版式区分开。
  assert.ok(html.includes('<div class="ds-wizard-panel">') && html.includes("<h2>参数与资源</h2>"), "表单面板应为无框区块");
  assert.ok(!html.includes('<section class="card ds-section-card">'), "向导表单面板不再套卡片");
  assert.ok(tokensCss.includes(".ds-wizard-panel .ds-section-card-head{border-bottom:1px solid var(--line)"), "无框面板标题行下应有分隔线");
  assert.ok(!html.includes("console-form-panel"), "旧表单面板类应已撤下");
  assert.ok(html.includes('data-param-range="epochs"') && html.includes('data-param-hint="epochs"'), "数值参数应带校验标记与提示位");
  assert.ok(html.includes('data-param-range="learning_rate"') && html.includes('data-param-hint="learning_rate"'), "学习率同样应带提示位");
  draft.step = 3;
  const review = check(renderWizard(ctx), "训练向导核对页");
  assert.ok(review.includes('<dl class="ds-meta-grid">'), "核对页应走元数据网格");
  assert.ok(review.includes("验证比例") && !review.includes("<dt>epochs</dt>"), "核对页仍用中文标签、不裸露配置键");
});

test("validateParamValue：合法与空值不提示，非数字/非整数/超范围给中文提示", () => {
  assert.equal(validateParamValue("epochs", "5"), "");
  assert.equal(validateParamValue("epochs", ""), "");
  assert.equal(validateParamValue("epochs", "  "), "");
  assert.equal(validateParamValue("epochs", "0"), "请输入 1–100 之间的整数");
  assert.equal(validateParamValue("epochs", "101"), "请输入 1–100 之间的整数");
  assert.equal(validateParamValue("epochs", "2.5"), "请输入 1–100 之间的整数");
  assert.equal(validateParamValue("epochs", "abc"), "请输入 1–100 之间的整数");
  assert.equal(validateParamValue("learning_rate", "0.01"), "");
  assert.equal(validateParamValue("learning_rate", "2"), "请输入 0.000001–1 之间的数值");
  assert.equal(validateParamValue("validation_ratio", "0.2"), "");
  assert.equal(validateParamValue("validation_ratio", "0.9"), "请输入 0.1–0.5 之间的数值");
  assert.equal(validateParamValue("seed", "42"), "");
  assert.equal(validateParamValue("lora_rank", "8"), "", "下拉项不走数值校验");
  assert.equal(validateParamValue("unknown_key", "x"), "", "未知键不提示");
  const fields = parameterFields({ epochs: 5, batch_size: 8, learning_rate: 0.01, validation_ratio: 0.2, seed: 42, max_length: 128, lora_rank: 4 }, true);
  assert.ok(fields.includes('data-param-hint="max_length"'), "LLM 参数应同样带提示位");
  assert.ok(!fields.includes("undefined") && !fields.includes("NaN"));
});

test("56-3 对抗数据：作业名与失败文本含标记时转义输出，不泄露 undefined/NaN", () => {
  const html = check(renderWorkflow(jobsCtx({ data: { data: [
    { id: "jx", name: XSS, task_type: "text_classification", status: "failed", device_kind: "cpu", result: {},
      model_name: "模型A", dataset_name: null, dataset_number: null, created_at: "2026-11-27T00:00:00Z" } ] } })), "对抗作业列表");
  assert.ok(html.includes("&lt;script&gt;") && !html.includes("<script>alert"), "作业名应转义");
  const strip = check(failureSummaryStrip({ path: "/runs", params: new URLSearchParams(),
    data: { failureSummary: { total_failed: 1, groups: [{ error_type: "unclassified", error_label: "未分类", count: 1,
      first_seen_at: "2026-11-12T10:00:00Z", last_seen_at: "2026-11-12T10:00:00Z", latest_job_id: "j1", latest_job_name: "x", latest_error: XSS }] } } }), "对抗失败分组条");
  assert.ok(strip.includes("&lt;script&gt;") && !strip.includes("<script>alert"), "最近错误应转义");
});
