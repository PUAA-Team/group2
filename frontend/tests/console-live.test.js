import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { captureDraft, ensureDraft, initialDraft, persistTraining, renderWizard, updateTask } from "../live/training-wizard.js";
import { persistImport, renderDatasetImport } from "../live/dataset-import.js";
import { renderTrainingDetail } from "../live/job-detail.js";
import { pageChanged } from "../live/page-events.js";

function context(query = "") {
  return { workspace: { id: "w1" }, params: new URLSearchParams(query), access: { actions: ["training.write", "datasets.write"] }, data: {
    options: { models: [{ id: "m1", name: "文本模型", version: "v1", task_type: "text_classification", trainer_id: "text-classifier-v1" }, { id: "q1", name: "Qwen", version: "base-v1", task_type: "llm_sft", trainer_id: "qwen-lora-v1" }],
      datasets: [{ id: "d1", dataset_id: "data1", name: "文本数据", task_type: "text_classification", number: 1, sample_count: 20 }] }, projects: [], nodes: [] } };
}

test("从数据详情进入向导时选择匹配模型，切换数据入口刷新草稿", () => {
  const ctx = context("dataset_version=d1");
  ctx.data.options.models.reverse();
  assert.equal(ensureDraft(ctx).values.model_version_id, "m1");
  ctx.data.options.datasets.push({ id: "d2", task_type: "image_classification" });
  ctx.params.set("dataset_version", "d2");
  const draft = ensureDraft(ctx);
  assert.equal(draft.values.task_type, "image_classification");
  assert.equal(draft.values.model_version_id, "");
  assert.equal(draft.values.dataset_version_id, "d2");
});

test("四步训练使用各自字段，切步和重绘保留配置", () => {
  const ctx = context();
  const draft = ensureDraft(ctx); draft.values.name = "真实任务"; draft.values.dataset_version_id = "d1";
  const captions = ["任务与模型", "数据集", "参数与资源", "核对提交"];
  for (let step = 0; step < 4; step++) {
    draft.step = step;
    const html = renderWizard(ctx);
    assert.ok(html.includes(captions[step]) && html.includes('data-form="training-wizard"'));
    assert.equal(ensureDraft(ctx).values.name, "真实任务");
  }
  const fields = new FormData(); fields.set("learning_rate", "0.002");
  captureDraft(draft, fields); assert.equal(draft.values.learning_rate, 0.002);
  ctx.workspace = { id: "w2" }; assert.equal(ensureDraft(ctx).values.name, "");
});

test("数据集步骤导入使用按钮样式，参数模板操作区有对齐样式", () => {
  const ctx = context(), draft = ensureDraft(ctx);
  draft.step = 1;
  const datasetPage = renderWizard(ctx);
  assert.match(datasetPage, /<button[^>]*class="btn btn-secondary"[^>]*data-action="wizard-preview"[^>]*>样本预览<\/button>/);
  assert.match(datasetPage, /<a class="btn btn-secondary" href="#\/datasets\/new">导入数据集<\/a>/);
  draft.step = 2;
  assert.match(renderWizard(ctx), /<div class="heading-actions parameter-template-actions">/);
});

test("新建训练内容铺满页面，参数模板操作与选择框底部对齐", () => {
  const css = readFileSync(new URL("../live/console.css", import.meta.url), "utf8");
  assert.match(css, /\.console-stepper\{[^}]*width:100%/);
  assert.match(css, /\.console-wizard-form\{[^}]*width:100%/);
  assert.doesNotMatch(css, /\.console-stepper\{[^}]*max-width:1040px/);
  assert.doesNotMatch(css, /\.console-wizard-form\{[^}]*max-width:1040px/);
  assert.match(css, /\.parameter-template-actions\{[^}]*align-self:end/);
});

test("训练详情执行信息只显示一个状态标识", () => {
  const ctx = context();
  ctx.params = new URLSearchParams("tab=overview");
  ctx.data.item = { id: "j1", name: "草稿任务", kind: "train", status: "draft", config: { epochs: 1, batch_size: 8 }, result: {}, device_kind: "cpu", priority: 0, created_at: "2026-12-19T00:00:00Z", snapshot: { task_type: "text_classification" } };
  const html = renderTrainingDetail(ctx, () => "");
  const header = html.match(/<div class="card-header"><h2>执行信息<\/h2>[\s\S]*?<\/div>/)?.[0] || "";
  const text = header.replace(/<svg[\s\S]*?<\/svg>/g, "").replace(/<[^>]+>/g, "");
  assert.equal((text.match(/草稿/g) || []).length, 1);
  assert.match(header, /aria-label="草稿"/);
});

test("核对提交的字段标签列能完整显示 validation_ratio", () => {
  const ctx = context(), draft = ensureDraft(ctx);
  draft.step = 3;
  const html = renderWizard(ctx);
  assert.match(html, /<dl class="info-list live-info wizard-review-info">/);
  assert.ok(html.includes("<dt>validation_ratio</dt><dd>0.2</dd>"));
  const css = readFileSync(new URL("../live/console.css", import.meta.url), "utf8");
  assert.match(css, /\.live-info\.wizard-review-info>div\{[^}]*grid-template-columns:140px minmax\(0,1fr\)/);
});

test("日志搜索复用统一搜索栏结构并保持同一行", () => {
  const ctx = context();
  ctx.params = new URLSearchParams("tab=logs");
  ctx.data.item = { id: "j1", name: "训练", kind: "train", status: "running", config: {}, result: {} };
  ctx.data.events = [];
  const html = renderTrainingDetail(ctx, () => "");
  assert.ok(html.includes('<form class="toolbar-left live-search" data-form="logs-search">'));
  assert.match(html, /<div class="search-field"><svg[\s\S]*?<\/svg><input class="input" type="search" name="log_q"[^>]*\/><\/div><button class="btn btn-secondary" type="submit">搜索<\/button><\/form>/);
  assert.ok(html.includes('<div class="heading-actions"><a class="btn btn-secondary" href="/api/v1/workspaces/w1/jobs/j1/logs">下载完整日志</a>'));
});

test("训练详情提示与下方内容保持与指标页一致的间距", () => {
  const ctx = context();
  ctx.data.events = [];
  ctx.data.item = { id: "j1", name: "等待任务", kind: "train", status: "queued", queue_reason: "等待可见且规格匹配的设备", config: {}, result: {}, snapshot: { task_type: "text_classification" } };
  for (const tab of ["overview", "metrics", "logs", "outputs"]) {
    ctx.params = new URLSearchParams(`tab=${tab}`);
    const html = renderTrainingDetail(ctx, () => '<section class="execution-chart">图表</section>');
    assert.ok(html.includes('<div class="notice execution-notice">等待可见且规格匹配的设备</div>'));
  }
  ctx.params = new URLSearchParams("tab=overview");
  ctx.data.item.error = "执行失败";
  const failed = renderTrainingDetail(ctx, () => "");
  assert.ok(failed.includes('<div class="notice notice-danger execution-notice" role="alert">执行失败</div>'));
  const css = readFileSync(new URL("../live/live.css", import.meta.url), "utf8");
  assert.match(css, /\.execution-notice \{[^}]*margin-bottom:24px/);
  assert.match(css, /\.execution-notice \+ \.execution-charts \{[^}]*margin-top:0/);
});

test("更换任务切换兼容模型和默认参数，复制任务不修改原记录", () => {
  const ctx = context(), draft = initialDraft(ctx);
  updateTask(draft, ctx.data.options, "llm_sft", "q1");
  assert.equal(draft.values.device_kind, "cuda"); assert.equal(draft.values.batch_size, 1); assert.equal(draft.values.dataset_version_id, "");
  const source = { id: "job1", name: "原实验", model_version_id: "q1", dataset_version_id: "sft1", config: { epochs: 3 } };
  const copy = initialDraft(context("copy=job1"), source);
  assert.equal(copy.editId, null); assert.equal(copy.values.name, "原实验 · 副本"); assert.equal(copy.values.epochs, 3); assert.equal(source.name, "原实验");
});

test("数据版本选择后立即更新预览按钮并清除旧样本", t => {
  const ctx = context(); ensureDraft(ctx).step = 1; ctx.wizard.preview = { samples: [{ text: "旧样本" }] };
  const values = new FormData(); values.set("dataset_version_id", "d1");
  t.mock.method(globalThis, "FormData", function(form) { return form.values; });
  let renders = 0;
  const target = { form: { dataset: { form: "training-wizard" }, values }, matches(selector) { return selector === "[data-wizard-dataset]"; } };
  pageChanged(target, ctx, () => { renders++; });
  assert.equal(renders, 1); assert.equal(ctx.wizard.values.dataset_version_id, "d1"); assert.equal(ctx.wizard.preview, null);
});

test("训练提交失败重试沿用已创建草稿，不重复创建任务", async () => {
  const ctx = context(); ctx.wizard = initialDraft(ctx); Object.assign(ctx.wizard.values, { name: "实验", dataset_version_id: "d1" });
  let creates = 0, submits = 0;
  const api = { async request(path, options = {}) {
    if (options.method === "POST" && path.endsWith("/jobs")) { creates++; return { data: { id: "j1", revision: 1, status: "draft" } }; }
    if (path.endsWith("/submit")) { submits++; if (submits === 1) throw new Error("暂时失败"); return { data: { id: "j1", revision: 2, status: "queued" } }; }
    return { data: { id: "j1", revision: 1, status: "draft" } };
  } };
  await assert.rejects(persistTraining(api, ctx, true));
  assert.equal(await persistTraining(api, ctx, true), "/runs/j1"); assert.equal(creates, 1); assert.equal(submits, 2);
});

test("新建导入失败不保留数据集ID，重试仍调用原子接口", async () => {
  const file = new File(["text,label\na,x\nb,y\n"], "sample.csv", { type: "text/csv" });
  const draft = { workspaceId: "w1", name: "样本", task_type: "text_classification", file, preview: { samples: [] } };
  let imports = 0;
  const api = { async request(path, options) {
    assert.equal(path, "/workspaces/w1/dataset-imports");
    assert.equal(options.body.get("name"), "样本");
    assert.equal(options.body.get("task_type"), "text_classification");
    assert.equal(options.body.get("file"), file);
    imports++; if (imports === 1) throw new Error("网络失败");
    return { data: { dataset: { id: "d1" }, version: { id: "v1" } } };
  } };
  await assert.rejects(persistImport(api, draft));
  assert.equal(draft.datasetId, undefined);
  assert.equal(await persistImport(api, draft), "/datasets/d1");
  assert.equal(imports, 2); assert.equal(draft.datasetId, "d1"); assert.equal(draft.importedVersionId, "v1");
});

test("已有数据集导入版本只追加版本并保留原数据集", async () => {
  const file = new File(["text,label\na,x\nb,y\n"], "sample.csv", { type: "text/csv" });
  const draft = { workspaceId: "w1", datasetId: "d1", name: "样本", task_type: "text_classification", file, preview: { samples: [] } };
  const calls = [];
  const api = { async request(path, options) {
    calls.push({ path, body: options.body }); return { data: { id: "v2", number: 2 } };
  } };
  assert.equal(await persistImport(api, draft), "/datasets/d1");
  assert.equal(calls.length, 1); assert.equal(calls[0].path, "/workspaces/w1/datasets/d1/versions");
  assert.equal(calls[0].body.has("name"), false); assert.equal(calls[0].body.get("file"), file);
});

test("独立导入页和任务日志转义正文，指标来自传入真实事件", () => {
  const ctx = context();
  ctx.importDraft = { key: "new", workspaceId: "w1", name: "<b>数据</b>", task_type: "text_classification", file: null, preview: null };
  const html = renderDatasetImport(ctx); assert.ok(html.includes("&lt;b&gt;数据&lt;/b&gt;") && html.includes('data-form="dataset-import"') && html.includes("导入并创建数据集"));
  ctx.importDraft.datasetId = "d1";
  const versionHtml = renderDatasetImport(ctx);
  assert.ok(versionHtml.includes("导入数据版本") && versionHtml.includes(">导入版本</button>"));
  ctx.params = new URLSearchParams("tab=logs&log_q=ERROR");
  ctx.data.item = { id: "j1", name: "训练", kind: "train", status: "running", config: {}, result: {} };
  ctx.data.events = [{ type: "log", payload: { message: "INFO 开始" } }, { type: "log", payload: { message: "ERROR <script>" } }];
  const logs = renderTrainingDetail(ctx, () => { throw new Error("日志页不渲染图表"); });
  assert.ok(logs.includes("ERROR &lt;script&gt;") && !logs.includes("INFO 开始") && logs.includes("下载完整日志"));
});

test("导入页只由“选择文件”按钮打开文件选择，并在独立文本中显示文件名", () => {
  const ctx = context();
  ctx.importDraft = { key: "new", workspaceId: "w1", name: "", task_type: "text_classification", file: null, preview: null };
  const empty = renderDatasetImport(ctx);
  assert.ok(!empty.includes("选择数据文件") && !empty.includes("console-upload-zone"));
  const picker = empty.match(/<div class="console-file-picker">[\s\S]*?<\/div>/)?.[0];
  assert.ok(picker, "缺少独立的文件选择区域");
  assert.match(picker, /<input id="dataset-import-file" class="console-file-input" type="file" name="file" accept="\.csv" data-import-file aria-label="上传文件" \/>/);
  assert.match(picker, /<label class="btn btn-secondary console-file-trigger" for="dataset-import-file">选择文件<\/label>/);
  assert.match(picker, /<span class="console-file-name" title="未选择文件">未选择文件<\/span>/);

  ctx.importDraft.file = { name: '我的<样本>.csv', size: 2048 };
  const selected = renderDatasetImport(ctx);
  assert.ok(selected.includes('>我的&lt;样本&gt;.csv</span>'));
  assert.ok(!selected.includes('>未选择文件</span>'));
  assert.ok(selected.includes("2.0 KiB"));
});

test("导入页固定显示文件大小，并始终显示右侧字段映射卡片", () => {
  const ctx = context();
  ctx.importDraft = { key: "new", workspaceId: "w1", name: "", task_type: "text_classification", file: null, preview: null };
  const empty = renderDatasetImport(ctx);
  assert.match(empty, /<section class="card console-import-mapping">/);
  assert.match(empty, /<dt>文件大小<\/dt><dd>--<\/dd>/);
  assert.ok(!empty.includes('data-action="import-inspect"') && !empty.includes(">字段映射</button>"));
  assert.match(empty, /data-import-column="text"[^>]*disabled/);
  assert.match(empty, /data-import-column="label"[^>]*disabled/);
  assert.ok(empty.includes('<option value="" selected disabled>请先选择文件</option>'));
  assert.match(empty, /<span>未导入字段<\/span><div class="console-mapping-tags"/);

  ctx.importDraft.file = { name: "自定义.csv", size: 3072 };
  ctx.importDraft.preview = null;
  const selected = renderDatasetImport(ctx);
  assert.match(selected, /<dt>文件大小<\/dt><dd>3\.0 KiB<\/dd>/);
  assert.ok(!selected.includes("<dt>文件大小</dt><dd>--</dd>"));
});

test("校验结果标题外置且状态在同一行，样本表使用固定列和滚动容器", () => {
  const ctx = context();
  const samples = Array.from({ length: 12 }, (_, index) => ({ text: `样本${index + 1}`, label: index % 2 ? "正向" : "负向" }));
  ctx.importDraft = {
    key: "new", workspaceId: "w1", name: "", task_type: "text_classification", file: { name: "评论.csv", size: 8192 },
    inspection: { columns: ["评论内容", "情感结论", "用户编号", "备注"], targets: [{ name: "text", required: true }, { name: "label", required: false }], suggested_mapping: { text: "评论内容", label: "情感结论" } },
    columnMapping: { text: "评论内容", label: "情感结论" },
    preview: { status: "available", sample_count: 12, format: "csv", sha256: "a".repeat(64), samples },
  };
  const html = renderDatasetImport(ctx);
  const mapping = html.match(/<section class="card console-import-mapping">[\s\S]*?<\/section>/)?.[0];
  assert.ok(mapping, "缺少字段映射卡片");
  assert.match(mapping, /live-field-grid/);
  assert.match(mapping, /<option value="评论内容" selected>评论内容<\/option>/);
  assert.ok(mapping.includes('<option value="" disabled>选择文件字段</option>'));
  assert.ok(mapping.includes('<option value="">不导入此字段</option>'));
  assert.ok(mapping.indexOf("<span>未导入字段</span>") < mapping.indexOf('<div class="console-mapping-tags">'));
  assert.ok(mapping.includes("用户编号") && mapping.includes("备注") && !mapping.includes('<span class="chip">评论内容</span>'));

  const selectedMapping = ctx.importDraft.columnMapping;
  ctx.importDraft.columnMapping = { text: "评论内容", label: null };
  ctx.importDraft.preview = null;
  const unmapped = renderDatasetImport(ctx);
  const unmappedMapping = unmapped.match(/<section class="card console-import-mapping">[\s\S]*?<\/section>/)?.[0] || "";
  assert.ok(unmappedMapping.includes('<option value="" selected>不导入此字段</option>'));
  assert.ok(unmappedMapping.includes('<span class="chip">情感结论</span>'));
  ctx.importDraft.columnMapping = selectedMapping;
  ctx.importDraft.preview = { status: "available", sample_count: 12, format: "csv", sha256: "a".repeat(64), samples };

  const validation = html.match(/<section class="card console-import-validation">[\s\S]*?<\/section>/)?.[0];
  assert.ok(validation, "缺少校验结果卡片");
  assert.ok(html.includes('<div class="section-heading"><h2>校验结果</h2></div><section class="card console-import-validation">'));
  assert.ok(!validation.includes("<h2>校验结果</h2>"));
  assert.match(validation, /class="console-validation-row"/);
  assert.ok(validation.includes("样本数") && validation.includes("格式") && validation.includes("SHA256"));
  assert.ok(validation.includes("console-validation-status") && validation.includes("可训练"));
  assert.ok(html.indexOf('class="card console-import-validation"') > html.indexOf('class="card console-import-mapping"'));

  const sampleHtml = html.slice(html.indexOf('class="console-sample-window"'), html.indexOf('class="console-wizard-footer"'));
  assert.ok(sampleHtml.includes('class="table console-sample-table columns-2"'));
  const sampleRows = sampleHtml.match(/<tbody>([\s\S]*?)<\/tbody>/)?.[1] || "";
  assert.equal((sampleRows.match(/<tr>/g) || []).length, 12);
  assert.ok(sampleRows.includes('<div class="live-sample" title="样本1">样本1</div>') && sampleRows.includes('<div class="live-sample" title="样本12">样本12</div>'));
  assert.ok(!sampleHtml.includes("console-sample-controls") && !sampleHtml.includes("import-samples-") && !sampleHtml.includes("当前 "));
});
