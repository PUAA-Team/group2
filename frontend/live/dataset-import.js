import { badge, breadcrumb, btn, can, card, e, fieldsInfo, input, options, pageHeader, raw, select, STATUS, table, tag, TASKS, workspaceRequired } from "./components.js?v=stage22a-sample-scroll-2";

const formats = { text_classification: ["CSV", ".csv", "text,label\n示例文本,类别A"], image_classification: ["ZIP", ".zip", "labels.csv\nfilename,label\nimages/sample.png,类别A"], llm_sft: ["JSONL", ".jsonl", '{"instruction":"任务指令","input":"输入内容","output":"预期输出"}'] };
const mappingLabels = { text: "文本", label: "标签", filename: "图片路径", instruction: "指令", input: "输入", output: "输出" };
const mappingTargets = {
  text_classification: [{ name: "text", required: true }, { name: "label", required: false }],
  image_classification: [{ name: "filename", required: true }, { name: "label", required: false }],
  llm_sft: [{ name: "instruction", required: true }, { name: "input", required: false }, { name: "output", required: true }],
};

function filePicker(draft, accept) {
  const filename = draft.file?.name || "未选择文件";
  return `<div class="console-file-picker"><input id="dataset-import-file" class="console-file-input" type="file" name="file" accept="${e(accept)}" data-import-file /><label class="btn btn-secondary console-file-trigger" for="dataset-import-file">选择文件</label><span class="console-file-name" title="${e(filename)}">${e(filename)}</span></div>`;
}

export function ensureImport(ctx) {
  const target = ctx.params?.get("dataset") || "new";
  if (!ctx.importDraft || ctx.importDraft.workspaceId !== ctx.workspace.id || ctx.importDraft.key !== target) {
    const dataset = ctx.data.importTarget;
    ctx.importDraft = { key: target, workspaceId: ctx.workspace.id, datasetId: dataset?.id || null, name: dataset?.name || "", task_type: dataset?.task_type || "text_classification", description: "", file: null, preview: null, inspection: null, columnMapping: null, inspecting: false, inspectionToken: 0, error: "" };
  }
  return ctx.importDraft;
}

export function renderDatasetImport(ctx) {
  if (!ctx.workspace) return pageHeader("导入数据集") + workspaceRequired(ctx);
  if (!can(ctx, "datasets.write")) return pageHeader("无权导入数据");
  if (ctx.data.importTarget?.archived) return pageHeader('导入数据版本') + `<div class="notice">数据集已归档，请先恢复。</div><a class="entity-link" href="#/datasets/${e(ctx.data.importTarget.id)}">查看数据集</a>`;
  const draft = ensureImport(ctx), [format, accept, template] = formats[draft.task_type];
  const preview = draft.preview;
  const keys = Object.keys(preview?.samples[0] || {});
  const basic = card(`<div class="card-header"><h2>基本信息</h2></div><div class="stack">${input("数据集名称", "name", draft.name, `required maxlength="100" ${draft.datasetId ? "readonly" : ""}`)}${select("任务类型", "task_type", options(Object.entries(TASKS), draft.task_type), `data-import-task ${draft.datasetId ? "disabled" : ""}`)}</div>`, "console-import-basic");
  const templateCard = card(`<div class="card-header"><h2>格式模板</h2>${btn("下载模板", "template", draft.task_type)}</div><pre class="template-preview">${e(template)}</pre>`, "console-import-template");
  const upload = card(`<div class="card-header"><h2>上传文件</h2>${tag(format)}</div>${filePicker(draft, accept)}${fieldsInfo([["文件大小", draft.file ? `${(draft.file.size / 1024).toFixed(1)} KiB` : "--"]])}<div class="heading-actions">${btn("校验并预览", "import-preview", "", "secondary", !draft.file || draft.inspecting)}</div>`, "console-import-upload");
  const mapping = card(`<div class="card-header"><h2>字段映射</h2></div>${mappingFields(draft)}`, "console-import-mapping");
  const importingVersion = !!draft.datasetId;
  return breadcrumb([["数据集", "/datasets"], [importingVersion ? "导入数据版本" : "导入数据集"]]) + pageHeader(importingVersion ? "导入数据版本" : "导入数据集") +
    `<form data-form="dataset-import"><div class="notice notice-danger" data-import-error role="alert" ${draft.error ? "" : "hidden"}>${e(draft.error || "")}</div><div class="console-import-layout">${basic}${templateCard}${upload}${mapping}</div>` +
    (preview ? validationResult(preview) + sampleWindow(preview, keys) : "") +
    `<div class="console-wizard-footer"><a class="btn btn-secondary" href="#/datasets">取消</a><button class="btn btn-primary" type="submit">${importingVersion ? "导入版本" : "导入并创建数据集"}</button></div></form>`;
}

function mappingFields(draft) {
  const targets = draft.inspection?.targets || mappingTargets[draft.task_type] || [];
  const columns = draft.inspection?.columns || [];
  const selected = new Set(Object.values(draft.columnMapping || {}).filter(Boolean));
  const ignored = columns.filter(column => !selected.has(column));
  const fields = targets.map(target => {
    const chosen = draft.columnMapping?.[target.name] || "";
    const placeholder = draft.inspecting ? "正在识别字段" : !draft.inspection ? (draft.file ? "识别失败" : "请先选择文件") : target.required ? "选择文件字段" : "不导入此字段";
    const placeholderOption = `<option value=""${chosen ? "" : " selected"}${target.required ? " disabled" : ""}>${e(placeholder)}</option>`;
    return select(mappingLabels[target.name] || target.name, "column_" + target.name, placeholderOption + options(columns.map(name => [name, name]), chosen), `data-import-column="${target.name}" ${target.required ? "required" : ""} ${draft.inspection ? "" : "disabled"}`);
  }).join("");
  const chips = ignored.length ? ignored.map(tag).join("") : '<span class="console-mapping-empty">—</span>';
  return `<div class="console-mapping-fields live-field-grid">${fields}</div><div class="field console-mapping-ignored"><span>未导入字段</span><div class="console-mapping-tags">${chips}</div></div>`;
}

function validationResult(preview) {
  return `<div class="section-heading"><h2>校验结果</h2></div>` + card(`<div class="console-validation-row"><div class="console-validation-item"><span>样本数</span><strong>${e(preview.sample_count)}</strong></div><div class="console-validation-item"><span>格式</span>${tag(String(preview.format || "").toUpperCase())}</div><div class="console-validation-item console-validation-sha"><span>SHA256</span><code title="${e(preview.sha256)}">${e(preview.sha256)}</code></div><div class="console-validation-item console-validation-status">${badge(STATUS[preview.status] || preview.status)}</div></div>`, "console-import-validation");
}

function sampleWindow(preview, keys) {
  const samples = preview.samples || [];
  const rows = samples.map(row => keys.map(key => raw(`<div class="live-sample" title="${e(row[key])}">${e(row[key])}</div>`)));
  return `<section class="console-sample-window" aria-label="样本预览"><div class="section-heading"><h2>样本预览</h2>${tag(`前 ${samples.length} 条`)}</div>${table(keys, rows, "暂无样本", `console-sample-table columns-${keys.length}`)}</section>`;
}

export async function inspectImport(api, draft) {
  const file = draft.file, task = draft.task_type;
  if (!file) throw new Error('请选择数据文件');
  const form = new FormData(); form.set('file', file); form.set('task_type', task);
  const result = (await api.request(`/workspaces/${draft.workspaceId}/dataset-column-inspection`, { method: 'POST', body: form })).data;
  if (draft.file !== file || draft.task_type !== task) throw new Error('文件已变化，请重新识别字段');
  draft.inspection = result; draft.columnMapping = result.suggested_mapping; draft.preview = null; draft.inspecting = false;
}

export async function previewImport(api, draft) {
  if (!draft.file) throw new Error("请选择数据文件");
  const file = draft.file, task = draft.task_type, mapping = JSON.stringify(draft.columnMapping ?? null);
  const form = new FormData(); form.set("file", draft.file); form.set("task_type", draft.task_type);
  if (draft.columnMapping) form.set('column_mapping', mapping);
  const result = (await api.request(`/workspaces/${draft.workspaceId}/dataset-previews`, { method: "POST", body: form })).data;
  if (draft.file !== file || draft.task_type !== task || JSON.stringify(draft.columnMapping ?? null) !== mapping) throw new Error('文件或映射已变化，请重新预览');
  draft.preview = result;
  return draft.preview;
}

export async function persistImport(api, draft) {
  if (!draft.file) throw new Error("请选择数据文件");
  if (!draft.name.trim()) throw new Error("请填写数据集名称");
  if (!draft.preview) await previewImport(api, draft);
  const base = `/workspaces/${draft.workspaceId}`;
  const form = new FormData(); form.set("file", draft.file);
  if (draft.columnMapping) form.set('column_mapping', JSON.stringify(draft.columnMapping));
  if (draft.datasetId) {
    await api.request(base + `/datasets/${draft.datasetId}/versions`, { method: "POST", body: form });
    return `/datasets/${draft.datasetId}`;
  }
  form.set("name", draft.name.trim());
  form.set("task_type", draft.task_type);
  form.set("description", draft.description || "");
  const imported = await api.request(base + "/dataset-imports", { method: "POST", body: form });
  // 只有完整成功后才记录数据集 ID；失败重试仍走原子新建接口。
  draft.datasetId = imported.data.dataset.id;
  draft.importedVersionId = imported.data.version.id;
  return `/datasets/${draft.datasetId}`;
}
