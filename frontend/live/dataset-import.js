import { badge, btn, can, card, e, fieldsInfo, input, options, pageHeader, raw, select, STATUS, table, tag, TASKS, workspaceRequired } from "./components.js?v=stage20a-2";

const formats = { text_classification: ["CSV", ".csv", "text,label\n示例文本,类别A"], image_classification: ["ZIP", ".zip", "labels.csv\nfilename,label\nimages/sample.png,类别A"], llm_sft: ["JSONL", ".jsonl", '{"instruction":"任务指令","input":"输入内容","output":"预期输出"}'] };
const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

function checkImportFile(draft) {
  if (!draft.file) throw new Error('请选择数据文件');
  const [name, suffix] = formats[draft.task_type] || [];
  if (!suffix || !draft.file.name.toLowerCase().endsWith(suffix)) throw new Error(`当前任务请上传 ${name || '受支持格式'} 文件`);
  if (draft.file.size > MAX_UPLOAD_BYTES) throw new Error('文件超过 10 MiB 上限，请缩小文件后重试');
}

export function ensureImport(ctx) {
  const target = ctx.params?.get("dataset") || "new";
  if (!ctx.importDraft || ctx.importDraft.workspaceId !== ctx.workspace.id || ctx.importDraft.key !== target) {
    const dataset = ctx.data.importTarget;
    ctx.importDraft = { key: target, workspaceId: ctx.workspace.id, datasetId: dataset?.id || null, name: dataset?.name || "", task_type: dataset?.task_type || "text_classification", description: "", file: null, preview: null, inspection: null, columnMapping: null, error: "" };
  }
  return ctx.importDraft;
}

export function renderDatasetImport(ctx) {
  if (!ctx.workspace) return pageHeader("导入数据集") + workspaceRequired(ctx);
  if (!can(ctx, "datasets.write")) return pageHeader("无权导入数据");
  if (ctx.data.importTarget?.archived) return pageHeader('导入数据版本') + `<div class="notice">数据集已归档，请先恢复。</div><a class="entity-link" href="#/datasets/${e(ctx.data.importTarget.id)}">查看数据集</a>`;
  const draft = ensureImport(ctx), [format, accept, template] = formats[draft.task_type];
  const preview = draft.preview;
  const mapping = mappingFields(draft);
  const keys = Object.keys(preview?.samples[0] || {});
  const formatHelp = draft.task_type === 'text_classification'
    ? '保留 text,label 两列表头；未标注样本的 label 单元格留空。'
    : draft.task_type === 'image_classification'
      ? '压缩包内放入 labels.csv 和对应图片；未标注图片的 label 单元格留空。'
      : '每行一个 JSON 对象，instruction 和 output 必填，input 可留空。';
  const uploadCard = card(`<div class="card-header"><h2>上传文件</h2>${tag(format)}</div>` +
    `<label class="console-upload-zone"><strong>${draft.file ? e(draft.file.name) : '选择数据文件'}</strong><input class="input live-file" type="file" name="file" accept="${accept}" data-import-file aria-label="选择数据文件" /></label>` +
    `<p class="live-help">${e(formatHelp)}单文件上限 10 MiB；实际限制以平台设置为准。</p>` +
    (draft.file ? fieldsInfo([['文件大小', `${(draft.file.size / 1024).toFixed(1)} KiB`]]) : '') +
    `<div class="heading-actions">${btn(draft.inspection ? '校验并预览' : '识别字段并预览', 'import-preview', '', 'secondary', !draft.file)}</div>`);
  return `<div class="breadcrumb"><a href="#/datasets">数据集</a><span>/</span><span>导入数据集</span></div>` + pageHeader(draft.datasetId ? "导入数据版本" : "导入数据集") +
    `<form data-form="dataset-import"><div class="notice notice-danger" data-import-error role="alert" ${draft.error ? "" : "hidden"}>${e(draft.error || "")}</div><div class="console-import-layout"><div class="stack">${card(`<div class="card-header"><h2>基本信息</h2></div><div class="stack">${input("数据集名称", "name", draft.name, `required maxlength="100" ${draft.datasetId ? "readonly" : ""}`)}${select("任务类型", "task_type", options(Object.entries(TASKS), draft.task_type), `data-import-task ${draft.datasetId ? "disabled" : ""}`)}</div>`)}${uploadCard}</div><aside class="stack">${card(`<div class="card-header"><h2>格式模板</h2>${btn("下载模板", "template", draft.task_type)}</div><pre class="template-preview">${e(template)}</pre>`)}${preview ? card(`<div class="card-header"><h2>校验结果</h2>${badge(STATUS[preview.status] || preview.status)}</div>${fieldsInfo([["样本数", e(preview.sample_count)], ["格式", tag(preview.format.toUpperCase())], ["SHA256", `<span class="live-break">${e(preview.sha256)}</span>`]])}`) : ""}</aside></div>` +
    `<div class="heading-actions">${btn('字段映射', 'import-inspect', '', 'secondary', !draft.file)}</div>${mapping}` +
    (preview ? `<div class="section-heading"><h2>样本预览</h2>${tag(`前 ${preview.samples.length} 条`)}</div>${table(keys, preview.samples.map(row => keys.map(key => raw(`<div class="live-sample">${e(row[key])}</div>`))))}` : "") +
    `<div class="console-wizard-footer"><a class="btn btn-secondary" href="#/datasets">取消</a><button class="btn btn-primary" type="submit">导入并创建版本</button></div></form>`;
}

function mappingFields(draft) {
  if (!draft.inspection) return '';
  const labels = { text: '文本', label: '标签', filename: '图片路径', instruction: '指令', input: '输入', output: '输出' };
  const ignored = draft.inspection.columns.filter(column => !Object.values(draft.columnMapping || {}).includes(column));
  return `<div class="section-heading"><h2>字段映射</h2></div><div class="live-field-grid">${draft.inspection.targets.map(target =>
    select(labels[target.name], 'column_' + target.name, options([['', target.required ? '请选择原字段' : '不提供'], ...draft.inspection.columns.map(name => [name, name])], draft.columnMapping?.[target.name] || ''), `data-import-column="${target.name}" ${target.required ? 'required' : ''}`)).join('')}</div>` +
    (ignored.length ? `<div class="heading-actions">${tag('未导入字段')}${ignored.map(tag).join('')}</div>` : '');
}

function uploadMapping(draft) {
  if (!draft.columnMapping) return null;
  const columns = draft.inspection?.columns || [];
  const expected = { text_classification: ['text', 'label'], image_classification: ['filename', 'label'], llm_sft: ['instruction', 'input', 'output'] }[draft.task_type] || [];
  const native = expected.every(name => name === 'input' || columns.includes(name)) &&
    expected.every(name => !columns.includes(name) || draft.columnMapping[name] === name) &&
    columns.every(name => expected.includes(name));
  return native ? null : draft.columnMapping;
}

export async function inspectImport(api, draft) {
  const file = draft.file, task = draft.task_type;
  checkImportFile(draft);
  const form = new FormData(); form.set('file', file); form.set('task_type', task);
  const result = (await api.request(`/workspaces/${draft.workspaceId}/dataset-column-inspection`, { method: 'POST', body: form })).data;
  if (draft.file !== file || draft.task_type !== task) throw new Error('文件已变化，请重新识别字段');
  draft.inspection = result; draft.columnMapping = result.suggested_mapping; draft.preview = null;
}

export async function previewImport(api, draft) {
  checkImportFile(draft);
  if (!draft.inspection && !draft.columnMapping) await inspectImport(api, draft);
  const names = { text: '文本', filename: '图片路径', instruction: '指令', output: '输出' };
  const missing = (draft.inspection?.targets || []).filter(target => target.required && !draft.columnMapping?.[target.name]);
  if (missing.length) throw new Error(`请先为${missing.map(target => names[target.name] || target.name).join('、')}选择原字段，再校验预览`);
  const file = draft.file, task = draft.task_type, mapping = JSON.stringify(draft.columnMapping ?? null);
  const form = new FormData(); form.set("file", draft.file); form.set("task_type", draft.task_type);
  const upload = uploadMapping(draft);
  if (upload) form.set('column_mapping', JSON.stringify(upload));
  const result = (await api.request(`/workspaces/${draft.workspaceId}/dataset-previews`, { method: "POST", body: form })).data;
  if (draft.file !== file || draft.task_type !== task || JSON.stringify(draft.columnMapping ?? null) !== mapping) throw new Error('文件或映射已变化，请重新预览');
  draft.preview = result;
  return draft.preview;
}

export async function persistImport(api, draft) {
  checkImportFile(draft);
  if (!draft.name.trim()) throw new Error("请填写数据集名称");
  if (!draft.preview) await previewImport(api, draft);
  const base = `/workspaces/${draft.workspaceId}`;
  // 保留已创建的资产ID，网络或上传失败后可重试同一资产。
  if (!draft.datasetId) draft.datasetId = (await api.request(base + "/datasets", { method: "POST", body: { name: draft.name, task_type: draft.task_type, description: draft.description || "" } })).data.id;
  const form = new FormData(); form.set("file", draft.file);
  const upload = uploadMapping(draft);
  if (upload) form.set('column_mapping', JSON.stringify(upload));
  await api.request(base + `/datasets/${draft.datasetId}/versions`, { method: "POST", body: form });
  return `/datasets/${draft.datasetId}`;
}
