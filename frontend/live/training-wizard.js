import { breadcrumb, btn, can, card, e, fieldsInfo, input, options, pageHeader, select, tag, TASKS, workspaceRequired } from "./components.js?v=stage22a-sample-scroll-2";
import { gpuOptions, nodeOptions } from "./resource-options.js?v=stage22a-sample-scroll-2";
import { lightweightTrainer, recommendedDevice, trainerDescription, trainingDevices, trainingRecipe } from "./trainer-options.js";
import { repairBatch } from "./training-diagnosis.js?v=stage22a-sample-scroll-2";

const steps = ["任务与模型", "数据集", "参数与资源", "核对提交"];
const numbers = ["epochs", "batch_size", "learning_rate", "validation_ratio", "seed", "max_length", "lora_rank"];
const defaults = task => ({ epochs: task === "llm_sft" ? 1 : 5, batch_size: task === "llm_sft" ? 1 : 8, learning_rate: task === "llm_sft" ? 0.0002 : 0.01, validation_ratio: 0.2, seed: 42, max_length: 128, lora_rank: 4, preemptible: false });

function draftKey(ctx) {
  for (const field of ["edit", "copy", "dataset_version", "model_version", "project"]) {
    const id = ctx.params?.get(field);
    if (field === "copy" && id && ctx.params.get("repair") === "oom") return "repair:" + id;
    if (id) return field + ":" + id;
  }
  return "new";
}

const permittedTasks = choices => choices?.allowed_training_types ?? Object.keys(TASKS);
const permittedModels = choices => (choices?.models || []).filter(item => permittedTasks(choices).includes(item.task_type) && item.trainable !== false);

export function initialDraft(ctx, source) {
  const models = permittedModels(ctx.data.options);
  const dataset = ctx.data.options?.datasets?.find(item => item.id === ctx.params?.get("dataset_version"));
  const selected = source?.model_version_id || ctx.params?.get("model_version");
  const model = models.find(item => item.id === selected) ||
    (dataset ? models.find(item => item.task_type === dataset.task_type) : models[0]);
  const task = model?.task_type || (permittedTasks(ctx.data.options).includes(dataset?.task_type) ? dataset.task_type : permittedTasks(ctx.data.options)[0]) || "text_classification";
  const key = draftKey(ctx);
  const batch = source && key === "repair:" + source.id ? repairBatch(ctx, source) : null;
  return { workspaceId: ctx.workspace.id, key, step: 0,
    repair: batch ? { original: source.config.batch_size, batch } : null,
    editId: ctx.params?.get("edit") ? source?.id : null, created: null, revision: source?.revision,
    values: { name: source ? source.name + (ctx.params?.get("edit") ? "" : " · 副本") : "", task_type: task,
      project_id: source?.project_id || ctx.params?.get("project") || "", model_version_id: model?.id || "",
      dataset_version_id: source?.dataset_version_id || ctx.params?.get("dataset_version") || "", device_kind: source?.device_kind || recommendedDevice(model, task),
      node_id: source?.node_id || "", device_id: source?.device_id || "", mock: Boolean(source?.mock), gpu_count: source?.gpu_count || 1,
      min_memory_mb: source?.min_memory_mb || 0, priority: source?.priority || 0,
      ...defaults(task), ...(source?.config || {}), ...(model?.adapter_rank ? { lora_rank: model.adapter_rank } : {}),
      ...(batch ? { batch_size: batch } : {}) } };
}

export function ensureDraft(ctx) {
  const key = draftKey(ctx);
  if (!ctx.wizard || ctx.wizard.workspaceId !== ctx.workspace.id || ctx.wizard.key !== key) ctx.wizard = initialDraft(ctx, ctx.data.sourceJob);
  return ctx.wizard;
}

export function captureDraft(draft, form) {
  const before = JSON.stringify(draft.values);
  const beforeNode = draft.values.node_id, beforeKind = draft.values.device_kind;
  if (form.get("preemptible_present")) draft.values.preemptible = form.has("preemptible");
  for (const [key, value] of form.entries()) if (!["submit_now", "parameter_template", "preemptible", "preemptible_present", "mock_mode", "gpu_count"].includes(key)) draft.values[key] = numbers.includes(key) || ["priority", "min_memory_mb"].includes(key) ? Number(value) : String(value);
  if (form.has("mock_mode")) {
    const mock = form.get("mock_mode") === "mock";
    const count = mock ? Number(form.get("gpu_count") || 1) : 1;
    if (mock !== draft.values.mock || count !== draft.values.gpu_count) { draft.values.node_id = ""; draft.values.device_id = ""; }
    draft.values.mock = mock;
    draft.values.gpu_count = count;
    if (mock) { draft.values.device_kind = "cuda"; draft.values.preemptible = false; }
  }
  if (form.has("device_kind") && beforeKind !== draft.values.device_kind) draft.values.node_id = "";
  if (draft.values.mock || draft.values.device_kind !== "cuda" || (form.has("node_id") && beforeNode !== draft.values.node_id)) draft.values.device_id = "";
  if (JSON.stringify(draft.values) !== before) draft.dirty = true;
  return draft;
}

export function updateTask(draft, choices, task, selected, previousModelId = draft.values.model_version_id) {
  draft.templateId = '';
  const model = permittedModels(choices).find(item => item.id === selected && item.task_type === task) || permittedModels(choices).find(item => item.task_type === task);
  const changed = task !== draft.values.task_type;
  Object.assign(draft.values, { task_type: task, model_version_id: model?.id || "", dataset_version_id: changed ? "" : draft.values.dataset_version_id });
  if (changed) Object.assign(draft.values, defaults(task));
  if (model?.adapter_rank) draft.values.lora_rank = model.adapter_rank;
  else if (previousModelId !== model?.id && task === "llm_sft") draft.values.lora_rank = defaults(task).lora_rank;
  if (changed || (previousModelId !== model?.id && task === "llm_sft")) {
    Object.assign(draft.values, { device_kind: draft.values.mock ? "cuda" : recommendedDevice(model, task), node_id: "", device_id: "" });
  }
}

export function parameterFields(values, llm, adapterRank) {
  return `<div class="live-field-grid">${[["epochs", "Epochs", 1, 100, 1], ["batch_size", "Batch size", 1, 64, 1], ["learning_rate", "Learning rate", 0.000001, 1, "any"], ["validation_ratio", "验证比例", 0.1, 0.5, 0.05], ["seed", "Seed", 0, 2147483647, 1], ...(llm ? [["max_length", "最大长度", 32, 512, 1]] : [])].map(([key, title, min, max, step]) => input(title, key, values[key], `required type="number" min="${min}" max="${max}" step="${step}"`)).join("")}${llm ? select("LoRA rank", "lora_rank", options(adapterRank ? [[adapterRank, `${adapterRank}（继承 Adapter）`]] : [[4, "4"], [8, "8"], [16, "16"]], adapterRank || values.lora_rank)) : ""}</div>`;
}

export function renderWizard(ctx) {
  if (!ctx.workspace) return pageHeader("新建训练") + workspaceRequired(ctx);
  if (!can(ctx, "training.write")) return pageHeader("无权创建训练");
  const draft = ensureDraft(ctx), v = draft.values, choices = ctx.data.options || { models: [], datasets: [] };
  const allowed = permittedTasks(choices);
  if (!allowed.length) return pageHeader("新建训练") + '<div class="notice">当前用户没有获准的训练类型，请联系管理员。</div>';
  const sourceModel = choices.models.find(item => item.id === ctx.data.sourceJob?.model_version_id ||
    item.id === ctx.params?.get("model_version"));
  if (sourceModel && !allowed.includes(sourceModel.task_type)) {
    return pageHeader("新建训练") + '<div class="notice">当前授权不允许启动来源配置的训练类型。</div>';
  }
  if (draft.key.startsWith("repair:") && (!draft.repair || repairBatch(ctx, ctx.data.sourceJob) !== draft.repair.batch)) {
    return pageHeader("新建训练") + '<div class="notice">无法应用诊断建议，请核对原任务、版本可用性及权限。</div>';
  }
  const model = choices.models.find(item => item.id === v.model_version_id);
  const compatible = choices.datasets.filter(item => item.task_type === v.task_type && !["validation", "test"].includes(item.provenance?.partition));
  const candidate = lightweightTrainer(v.task_type);
  const addLightweight = candidate && !permittedModels(choices).some(item => item.trainer_id === candidate) &&
    can(ctx, "models.write") && can(ctx, "datasets.write");
  let fields;
  if (draft.step === 0) fields = input("训练任务名称", "name", v.name, 'required maxlength="100"') + `<div class="live-field-grid">${select("任务类型", "task_type", options(Object.entries(TASKS).filter(([key]) => allowed.includes(key)), v.task_type), "required data-wizard-task")}${select("训练项目", "project_id", options([["", "未分组"], ...(ctx.data.projects || []).map(item => [item.id, item.name])], v.project_id))}</div>` +
    select("模型版本", "model_version_id", options(permittedModels(choices).filter(item => item.task_type === v.task_type).map(item => [item.id, `${item.name} / ${item.version}`]), v.model_version_id), "required data-wizard-model") + (model ? `<div class="console-selection">${tag(TASKS[v.task_type])}${tag(trainingRecipe(model))}${tag(model.version)}</div>` : '<div class="notice">请先登记兼容的模型版本。</div>') +
    (trainerDescription(model) ? `<p class="field-hint">${e(trainerDescription(model))}</p>` : "") +
    (addLightweight ? `<div class="heading-actions">${btn("添加本类型轻量模型和样本", "wizard-lightweight", "", "secondary", ctx.pageBusy)}</div>` : "");
  if (draft.step === 1) fields = select("数据集版本", "dataset_version_id", options([["", "请选择数据版本"], ...compatible.map(item => [item.id, `${item.name} / v${item.number} / ${item.sample_count} 条`])], v.dataset_version_id), "required data-wizard-dataset") +
    `<div class="heading-actions">${btn("样本预览", "wizard-preview", "", "secondary", !v.dataset_version_id)}<a class="btn btn-secondary" href="#/datasets/new">导入数据集</a></div>` + (draft.preview ? `<pre class="template-preview">${e(JSON.stringify(draft.preview.samples, null, 2))}</pre>` : "") + (!compatible.length ? '<div class="notice">当前任务尚无可训练的数据版本。</div>' : "");
  if (draft.step === 2) {
    const cards = !v.mock && v.device_kind === "cuda" ? select("显卡编号", "device_id", gpuOptions(ctx.data.nodes || [], v.node_id, v.device_id, v.min_memory_mb)) : "";
    const segSummary = v.task_type === "image_segmentation" ? '<div class="notice">小型 U-Net · 输入与预测 128 × 128 · 以 mIoU / Dice 评估 · 支持真实 CPU 或单 GPU。掩码采用最近邻缩放。</div>' : "";
    const templates = (ctx.data.parameterTemplates || []).filter(item => !item.archived && item.task_type === v.task_type && item.trainer_id === model?.trainer_id);
    fields = `<div class="live-field-grid">${select('参数模板', 'parameter_template', options([['', '选择模板'], ...templates.map(item => [item.id, item.name])], draft.templateId), 'data-parameter-template')}<div class="heading-actions parameter-template-actions">${btn('应用', 'param-apply', '', 'secondary', !draft.templateId)}${btn('另存模板', 'param-new', '', 'secondary', !model)}${btn('管理模板', 'param-manage')}</div></div>` +
      segSummary + parameterFields(v, v.task_type === 'llm_sft', model?.adapter_rank) + `<div class="section-heading"><h2>计算资源</h2></div><div class="live-field-grid">${select("训练模式", "mock_mode", options([["real", "真实训练"], ["mock", "模拟训练（不生成模型）"]], v.mock ? "mock" : "real"), "data-wizard-mock")}${v.mock ? input("模拟 GPU 卡数", "gpu_count", v.gpu_count, 'required type="number" min="1" max="8" data-wizard-mock') : ""}${select('设备', 'device_kind', options(trainingDevices(model, v.task_type, v.mock), v.device_kind), 'required data-wizard-gpu')}${select('计算节点', 'node_id', nodeOptions(ctx.data.nodes || [], 'train', v.device_kind, v.node_id, true, Boolean(v.mock), v.gpu_count), 'data-wizard-gpu')}${cards}${input('最低显存 / MiB', 'min_memory_mb', v.min_memory_mb, 'type="number" min="0" max="1048576" required data-wizard-gpu')}${input('优先级', 'priority', v.priority, 'type="number" min="0" max="10" required')}</div>` + '<input type="hidden" name="preemptible_present" value="1"/><label class="check-item"><input type="checkbox" name="preemptible" ' + (v.preemptible ? 'checked' : '') + '/>允许被高优先级任务抢占（结束后从头重跑）</label>';
  }
  if (draft.step === 3) {
    const dataset = compatible.find(item => item.id === v.dataset_version_id);
    fields = fieldsInfo([["任务名称", e(v.name)], ["任务类型", tag(TASKS[v.task_type])], ["模型", e(model ? `${model.name} / ${model.version}` : "—")], ["数据集", e(dataset ? `${dataset.name} / v${dataset.number}` : "—")], ["训练模式", tag(v.mock ? `模拟训练 · ${v.gpu_count} 卡` : "真实训练")], ["设备", tag(v.device_kind === "cuda" ? "GPU" : "CPU")], ["节点", e(ctx.data.nodes?.find(node => node.id === v.node_id)?.name || "自动选择")], ["显卡编号", e(v.device_id ? ((ctx.data.nodes || []).flatMap(node => node.devices || []).find(device => device.id === v.device_id)?.hardware_id || v.device_id) : "自动选择")], ["可被抢占", tag(v.preemptible ? "是（从头重跑）" : "否")], ...numbers.filter(key => v.task_type === "llm_sft" || !["max_length", "lora_rank"].includes(key)).map(key => [key, e(v[key])])], "wizard-review-info");
  }
  const archivedProject = (ctx.data.projects || []).find(item => item.id === v.project_id)?.archived;
  return breadcrumb([["训练任务", "/runs"], [draft.editId ? "编辑草稿" : "新建训练"]]) + pageHeader(draft.editId ? "编辑训练草稿" : "新建训练") + (archivedProject ? '<div class="notice">项目已归档，请先恢复项目或选择其他项目。</div>' : '') +
    (draft.repair ? `<div class="notice">诊断建议 · Batch size ${draft.repair.original} → ${draft.repair.batch}，当前值 ${e(v.batch_size)}。请核对副本后再保存或提交。</div>` : "") +
    `<ol class="console-stepper">${steps.map((name, index) => `<li class="${index === draft.step ? "active" : index < draft.step ? "complete" : ""}" ${index === draft.step ? 'aria-current="step"' : ""}><span>${index + 1}</span><strong>${name}</strong></li>`).join("")}</ol>` +
    `<form data-form="training-wizard" class="console-wizard-form"><div class="notice notice-danger" data-wizard-error role="alert" ${draft.error ? "" : "hidden"}>${e(draft.error || "")}</div>${card(`<div class="card-header"><h2>${steps[draft.step]}</h2>${draft.step === 2 && can(ctx, "assistants.use") ? btn("智能参数", "assistant-parameters-new") : ""}</div><div class="stack">${fields}</div>`, "console-form-panel")}<div class="console-wizard-footer"><a class="btn btn-secondary" href="#/runs">返回列表</a><div class="heading-actions">${draft.step ? btn("上一步", "wizard-back") : ""}${draft.step < 3 ? btn("下一步", "wizard-next", "", "primary") : '<button class="btn btn-secondary" type="submit" name="intent" value="draft">保存草稿</button><button class="btn btn-primary" type="submit" name="intent" value="submit">提交训练</button>'}</div></div></form>`;
}

export function jobPayload(v) {
  // 训练提交与智能参数共用同一份任务载荷形状。
  return { name: v.name, kind: "train", project_id: v.project_id || null, model_version_id: v.model_version_id, dataset_version_id: v.dataset_version_id,
    device_kind: v.mock ? "cuda" : v.device_kind, mock: Boolean(v.mock), gpu_count: v.mock ? Number(v.gpu_count) : 1, node_id: v.node_id || null, ...(!v.mock && v.device_kind === "cuda" && v.device_id ? { device_id: v.device_id } : {}), min_memory_mb: Number(v.min_memory_mb), priority: Number(v.priority), config: { ...Object.fromEntries(numbers.map(key => [key, Number(v[key])])), preemptible: !v.mock && Boolean(v.preemptible) } };
}

export async function persistTraining(api, ctx, submitNow) {
  const draft = ctx.wizard, v = draft.values, base = `/workspaces/${draft.workspaceId}`;
  const payload = jobPayload(v);
  let job = draft.created;
  if (!job) {
    job = (await api.request(`${base}/jobs${draft.editId ? `/${draft.editId}` : ""}`, { method: draft.editId ? "PATCH" : "POST", revision: draft.revision, body: payload })).data;
    draft.created = job;
    draft.dirty = false;
  }
  if (job.status === "draft" && draft.dirty) {
    const current = (await api.request(`${base}/jobs/${job.id}`)).data;
    job = (await api.request(`${base}/jobs/${job.id}`, { method: "PATCH", revision: current.revision, body: payload })).data;
    draft.created = job; draft.dirty = false;
  }
  if (submitNow && job.status === "draft") {
    const current = (await api.request(`${base}/jobs/${job.id}`)).data;
    if (current.status === "draft") job = (await api.request(`${base}/jobs/${job.id}/submit`, { method: "POST", revision: current.revision })).data;
    else job = current;
    draft.created = job;
  }
  return `/runs/${job.id}`;
}
