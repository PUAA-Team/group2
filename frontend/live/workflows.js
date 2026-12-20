import { badge, btn, can, date, e, fieldsInfo, input, link, options, pageHeader, pager, raw, select, table, tag, TASKS, toolbar, workspaceRequired } from "./components.js?v=stage20a-2";
import { renderProjectCatalog, taskFilter } from "./catalog.js?v=stage20a-2";
import { renderTrainingDetail } from "./job-detail.js?v=stage20a-2";
import { versionFinder, currentModel, resetDatasetFinder } from "./version-finder.js?v=stage20a-2";
import { renderWizard } from "./training-wizard.js?v=stage20a-2";
import { openVersionComparison } from "./version-comparison.js?v=stage20a-2";
import { selectEvaluation, selectedEvaluations, evaluationMetrics, isResultPage, loadResults, renderResults, renderPrediction, renderCallHistory, renderEvaluationReport } from "./results.js?v=stage20a-2";
import { reviewButton } from './governance.js?v=stage20a-2';
import { renderProjectDetail } from './projects.js?v=stage20a-2';
import { canIssueKey, renderKeys } from './key-management.js?v=stage20a-2';
import { nodeOptions, syncResourceNodes } from "./resource-options.js?v=stage20a-2";

const routes = { "/runs": "train", "/admin/jobs": "train", "/evaluation": "evaluate", "/services": "service" };
const titles = { train: "训练任务", evaluate: "模型评估", service: "在线服务" };
export const JOB_STATUS = { draft: "草稿", queued: "排队中", preparing: "准备中", running: "运行中", ready: "在线", stopping: "停止中", stopped: "已停止", cancelled: "已取消", succeeded: "已完成", failed: "失败" };
const ended = ["cancelled", "stopped", "succeeded", "failed"];
function clearGeneratedKey(ctx) {
  ctx.generatedKey = null;
  ctx.generatedKeyWorkspace = null;
  ctx.generatedKeyId = null;
  ctx.generatedKeyService = null;
}

export async function refreshPendingCall(api, ctx) {
  const pending = ctx.pendingCall;
  if (!pending) return;
  const epoch = ctx.epoch;
  const current = () => epoch === ctx.epoch && ctx.pendingCall?.id === pending.id &&
    ctx.workspace?.id === pending.workspaceId && ctx.path === `/runs/${pending.jobId}`;
  let call;
  try {
    call = (await api.request(`/workspaces/${pending.workspaceId}/calls/${pending.id}`)).data;
  } catch (error) {
    if (!current()) return;
    if (![403, 404].includes(error.status)) throw error;
    call = { status: "failed", result: { error: "无法读取此调用，请检查权限或调用记录" } };
  }
  if (!current() || call.status === "pending") return;
  ctx.callResult = { job_id: pending.jobId, workspaceId: pending.workspaceId, status: call.status, result: call.result };
  ctx.pendingCall = null;
}

export function clearInactiveServiceData(ctx) {
  if (!selectedEvaluations(ctx).length) ctx.evaluationSelection = null;
  if (ctx.path !== "/api-keys" || ctx.generatedKeyWorkspace !== ctx.workspace?.id ||
      (ctx.generatedKeyService && (ctx.params?.get("key_service") !== ctx.generatedKeyService ||
        ctx.page > 1 || ctx.q || ctx.params?.get("key_status")))) {
    clearGeneratedKey(ctx);
  }
  const jobId = ctx.pendingCall?.jobId || ctx.callResult?.job_id;
  if (jobId && (ctx.path !== `/runs/${jobId}` || (ctx.pendingCall || ctx.callResult).workspaceId !== ctx.workspace?.id)) {
    ctx.pendingCall = null;
    ctx.callResult = null;
  }
}

export function workflowNavPath(ctx) {
  if (ctx.path === "/train/new") return "/projects";
  if (ctx.path?.startsWith("/runs/")) {
    if (ctx.data.item?.kind === "service") return "/services";
    if (ctx.data.item?.kind === "evaluate") return "/evaluation";
  }
  return ctx.path || "/home";
}

export const isWorkflowPage = path => isResultPage(path) || !!routes[path] || path === "/train/new" || path === "/projects" || path === "/api-keys" || /^\/(runs|projects)\/[^/]+$/.test(path);
const formFields = ["name", "model_version_id", "dataset_version_id", "project_id", "device_kind", "node_id"];

function inferenceFields(profile = {}) {
  const labels = profile.labels || [], mode = profile.mode || "generate";
  return select("输出方式", "inference_mode", options([["label", "标签分类"], ["generate", "自由生成"]], mode), "data-inference-mode") +
    `<div class="field"><label for="inference-instruction">任务指令</label><textarea id="inference-instruction" class="textarea" name="inference_instruction" maxlength="2048" rows="3" ${mode === "label" ? "required" : ""}>${e(profile.instruction || "")}</textarea></div>` +
    `<div class="field" data-inference-labels ${mode === "label" ? "" : "hidden"}><label for="inference-labels">输出标签</label><textarea id="inference-labels" class="textarea" name="inference_labels" rows="3" ${mode === "label" ? "required" : ""}>${e(labels.join("\n"))}</textarea></div>`;
}

function jobOptionsQuery(ctx, data, modelsOnly) {
  const params = new URLSearchParams();
  if (modelsOnly) params.set("models_only", "true");
  const job = data.sourceJob || data.item;
  if (!modelsOnly && (["/services", "/evaluation"].includes(ctx.path) || ["service", "evaluate"].includes(job?.kind))) params.set("available_only", "true");
  const models = job ? [job.model_version_id, job.output_model_version_id]
    : ctx.path === "/train/new" ? [ctx.params.get("model_version")] : ctx.params.getAll("model_version_id");
  for (const id of new Set(models.filter(Boolean))) params.append("model_version_id", id);
  const dataset = job?.dataset_version_id || (ctx.path === "/train/new" && ctx.params.get("dataset_version"));
  if (!modelsOnly && dataset) params.set("dataset_version_id", dataset);
  return params.size ? "?" + params : "";
}

export async function loadWorkflow(api, ctx, signal) {
  if (!ctx.workspace) return {};
  const base = `/workspaces/${ctx.workspace.id}`;
  if (isResultPage(ctx.path)) return loadResults(api, ctx, signal);
  const query = `page=${ctx.page}&page_size=20&q=${encodeURIComponent(ctx.q)}`;
  const detailId = ctx.path.match(/^\/runs\/([^/]+)$/)?.[1];
  let data;
  if (detailId) {
    const job = (await api.request(`${base}/jobs/${encodeURIComponent(detailId)}`, { signal })).data;
    let events = [], after = 0;
    for (let round = 0; round < 25; round++) {
      const batch = (await api.request(`${base}/jobs/${encodeURIComponent(detailId)}/events?after=${after}`, { signal })).data;
      events.push(...batch); if (batch.length < 200) break; after = batch.at(-1).seq;
    }
    data = { item: job, events };
    if (job.kind === 'evaluate' && job.status === 'succeeded') data.evaluationSummary = (await api.request(`${base}/jobs/${job.id}/evaluation-summary`, { signal })).data;
    if (job.kind === "service") {
      const history = new URLSearchParams({ page: ctx.page || 1, page_size: 20 });
      if (ctx.params.get("call_status")) history.set("status", ctx.params.get("call_status"));
      const [calls, statistics] = await Promise.all([api.request(`${base}/jobs/${job.id}/call-history?${history}`, { signal }), api.request(`${base}/jobs/${job.id}/call-statistics`, { signal })]);
      data.callHistory = calls; data.callStatistics = statistics.data;
    }
  } else if (ctx.path.startsWith('/projects/')) {
    data = { project: (await api.request(`${base}/projects/${encodeURIComponent(ctx.path.split('/').at(-1))}`, { signal })).data };
  } else if (ctx.path === "/train/new") {
    const source = ctx.params.get("edit") || ctx.params.get("copy");
    data = source ? { sourceJob: (await api.request(`${base}/jobs/${encodeURIComponent(source)}`, { signal })).data } : {};
    data.parameterTemplates = can(ctx, 'training.read') ? await api.all(`${base}/training-parameter-templates?status=all`, signal) : [];
  } else if (ctx.path === "/projects") data = await api.request(`${base}/project-catalog?${query}&status=${encodeURIComponent(ctx.params.get('status') || 'all')}`, { signal });
  else if (ctx.path === "/api-keys") {
    const filters = new URLSearchParams({ status: ctx.params.get('key_status') || 'all',
      page: ctx.page || 1, page_size: 20, q: ctx.q || "" });
    if (ctx.params.get('key_service')) filters.set('job_id', ctx.params.get('key_service'));
    const [keys, services] = await Promise.all([
      api.request(`${base}/service-keys?${filters}`, { signal }), api.all(`${base}/jobs?kind=service`, signal)
    ]);
    return { ...keys, services };
  }
  else {
    const filters = new URLSearchParams();
    for (const key of ["status", "device_kind", "task_type", "sort"]) if (ctx.params?.get(key)) filters.set(key, ctx.params.get(key));
    for (const id of ctx.params?.getAll("model_version_id") || []) filters.append("model_version_id", id);
    data = await api.request(`${base}/jobs?kind=${routes[ctx.path] || "train"}&${query}&${filters}${ctx.params?.get("project") ? `&project_id=${encodeURIComponent(ctx.params.get("project"))}` : ""}`, { signal });
  }
  const editable = ["training.write", "services.write"].some(action => can(ctx, action));
  if (editable) {
    const modelsOnly = !can(ctx, "datasets.read") && can(ctx, "services.write");
    const loadOptions = can(ctx, "models.read") && (modelsOnly || can(ctx, "datasets.read"));
    data.missingModelAccess = !can(ctx, "models.read");
    data.missingDatasetAccess = !can(ctx, "datasets.read");
    data.options = loadOptions
      ? (await api.request(`${base}/job-options${jobOptionsQuery(ctx, data, modelsOnly)}`, { signal })).data
      : { models: [], datasets: [] };
    data.projects = can(ctx, "training.read") ? await api.all(`${base}/projects?status=active`, signal) : [];
    const projectId = ctx.path === '/train/new' ? data.sourceJob?.project_id || ctx.params.get('project') : null;
    if (projectId && !data.projects.some(row => row.id === projectId)) data.projects.push((await api.request(`${base}/projects/${encodeURIComponent(projectId)}`, { signal })).data);
    data.nodes = can(ctx, "resources.read") ? await api.all(`${base}/resources`, signal) : [];
  }
  return data;
}

function metricValues(result = {}) {
  return [["准确率", result.accuracy === undefined ? "—" : `${(result.accuracy * 100).toFixed(1)}%`],
    ["Macro F1", result.macro_f1 === undefined ? "—" : result.macro_f1.toFixed(3)],
    ["Loss", result.validation_loss === undefined && result.loss === undefined ? "—" : Number(result.validation_loss ?? result.loss).toFixed(4)]];
}

export function metricChart(events, names, title) {
  const rows = events.filter(item => item.type === "metric").map(item => item.payload);
  const values = rows.flatMap(row => names.map(key => row[key]).filter(Number.isFinite));
  if (!values.length) return `<section class="execution-chart"><h2>${e(title)}</h2><div class="empty-state">暂无指标</div></section>`;
  const max = Math.max(...values, 0.01) * 1.12, min = Math.min(0, ...values), width = 600, height = 210;
  const colors = ["#176bc1", "#198a71"];
  const lines = names.map((key, index) => {
    const points = rows.map((row, position) => Number.isFinite(row[key]) ? `${52 + position / Math.max(1, rows.length - 1) * 522},${177 - (row[key] - min) / (max - min) * 148}` : null).filter(Boolean).join(" ");
    return `<polyline fill="none" stroke="${colors[index]}" stroke-width="2.4" points="${points}"/>` + rows.map((row, position) => Number.isFinite(row[key]) ? `<circle cx="${52 + position / Math.max(1, rows.length - 1) * 522}" cy="${177 - (row[key] - min) / (max - min) * 148}" r="3.2" fill="${colors[index]}"><title>Epoch ${e(row.epoch)} · ${e(key)} ${e(row[key])}</title></circle>` : "").join("");
  }).join("");
  return `<section class="execution-chart"><div class="section-heading"><h2>${e(title)}</h2><div class="heading-actions">${names.map((name, i) => `<span class="chart-legend" style="--line:${colors[i]}">${e(name)}</span>`).join("")}</div></div><svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${e(title)}">${[0, 1, 2, 3].map(i => `<line x1="52" y1="${29 + i * 49.3}" x2="574" y2="${29 + i * 49.3}" stroke="#e6eaf0"/><text x="43" y="${34 + i * 49.3}" text-anchor="end">${(max - (max - min) * i / 3).toFixed(2)}</text>`).join("")}${lines}<text x="52" y="203">Epoch ${e(rows[0].epoch)}</text><text x="574" y="203" text-anchor="end">${e(rows.at(-1).epoch)}</text></svg></section>`;
}

function idlePolicy(job) {
  const minutes = job.config?.idle_timeout_minutes;
  return minutes ? `${minutes} 分钟` : "未设置";
}

function evaluationDataOptions(datasets, task, selected) {
  const partitions = { train: "训练集", validation: "验证集", test: "测试集" };
  const choices = datasets.filter(row => row.task_type === task).map(row => {
    const partition = partitions[row.provenance?.partition];
    return [row.id, `${row.name} / v${row.number}${partition ? " · " + partition : ""}`];
  });
  return options([["", choices.length ? "请选择评估数据版本" : "暂无匹配的数据版本"], ...choices], selected);
}

function detail(ctx) {
  const job = ctx.data.item, write = can(ctx, job.kind === "service" ? "services.write" : "training.write");
  const actions = (job.status === "draft" && write ? btn("编辑草稿", "workflow-edit", job.id) + btn("提交", "workflow-submit", job.id, "primary") : "") +
    (job.status === "queued" && can(ctx, "resources.manage") ? btn("调整优先级", "workflow-priority", job.id) : "") +
    (!ended.includes(job.status) && write ? btn(job.status === "draft" || job.status === "queued" ? "取消任务" : "停止", "workflow-stop", job.id, "secondary", job.status === "stopping") : "") +
    (ended.includes(job.status) && write ? btn("重跑", "workflow-retry", job.id) : "") + reviewButton(ctx, job);
  const result = job.result || {}, events = ctx.data.events || [];
  const source = ctx.data.options?.models.find(item => item.id === job.model_version_id);
  const task = job.snapshot?.task_type || job.task_type || source?.task_type;
  const modelName = job.model_name || source?.name;
  const version = job.model_version || source?.version;
  const meta = [["状态", badge(JOB_STATUS[job.status])], ["任务类型", tag(TASKS[task] || "待提交")],
    ["模型版本", e(modelName && version ? `${modelName} / ${version}` : job.model_version_id)],
    ["执行设备", tag(job.device_kind === "cuda" ? "GPU" : "CPU")], ["优先级", e(job.priority ?? 0)], ["创建时间", e(date(job.created_at))]];
  if (job.kind === "service") {
    meta.push(["空闲停止", e(idlePolicy(job))]);
    const stats = ctx.data.callStatistics;
    if (job.status === "ready" && job.config?.idle_timeout_minutes) {
      if (stats?.pending) meta.push(["空闲计时", "请求完成后重新计时"]);
      else if (stats?.idle_stop_at) meta.push(["预计空闲停止", e(date(stats.idle_stop_at))]);
    }
    if (can(ctx, "services.read")) meta.push(["API Key", link("查看密钥", `/api-keys?key_service=${encodeURIComponent(job.id)}`)]);
    if (task === "llm_sft") {
      const profile = job.config.inference;
      meta.push(["输出方式", tag(profile?.mode === "label" ? "标签分类" : "自由生成")]);
      if (profile?.mode === "label") meta.push(["输出标签", profile.labels.map(tag).join(" ")]);
    }
  } else {
    meta.push(["评估数据", e(job.dataset_name ? `${job.dataset_name} / v${job.dataset_number}` : job.dataset_version_id || "—")]);
  }
  if (job.snapshot?.source_ref?.startsWith("artifact://") && can(ctx, "training.read")) {
    const parent = job.snapshot.source_ref.slice("artifact://".length);
    meta.push(["来源训练", link("查看产物", `/runs/${encodeURIComponent(parent)}?tab=outputs`)]);
  }
  let outcome = "";
  if (job.kind === "evaluate" && job.status === "succeeded") {
    const errors = can(ctx, "datasets.read") && Array.isArray(result.error_samples) && (result.error_samples.length || result.error_sample_count)
      ? link("错误样本", `/evaluation/errors/${job.id}`) : "";
    const deploy = can(ctx, "services.write") ? btn("部署此版本", "workflow-deploy", job.model_version_id, "primary") : "";
    outcome = `<div class="section-heading"><h2>评估结果</h2><div class="heading-actions">${errors}${deploy}</div></div>` +
      fieldsInfo(evaluationMetrics(result, task)) + renderEvaluationReport(ctx);
    if (result.confusion_matrix?.length && result.labels) {
      outcome += `<div class="section-heading"><h2>混淆矩阵</h2>${tag("行：实际 / 列：预测")}</div>` +
        `<div class="evaluation-matrix">${table(["类别", ...result.labels], result.confusion_matrix.map((row, i) => [result.labels[i], ...row]))}</div>`;
    }
  }
  const predictionHtml = ctx.callResult?.job_id === job.id ? renderPrediction(ctx.callResult) : "";
  const invoke = job.kind === "service" && can(ctx, "services.invoke") ? `<div class="section-heading"><h2>调用测试</h2>${btn("发送请求", "workflow-invoke", job.id, "primary", job.status !== "ready" || ctx.pendingCall?.jobId === job.id)}</div>${predictionHtml}` : "";
  return `<div class="breadcrumb"><a href="#${job.kind === "train" ? "/runs" : job.kind === "service" ? "/services" : "/evaluation"}">${titles[job.kind]}</a><span>/</span>${e(job.name)}</div>` + pageHeader(job.name, "", actions) +
    (job.kind === "service" ? `<div class="service-summary">${fieldsInfo(meta)}</div>` : fieldsInfo(meta)) +
    (job.queue_reason ? `<div class="notice">${e(job.queue_reason)}</div>` : "") +
    (job.error ? `<div class="notice notice-danger" role="alert">${e(job.error)}</div>` : "") + outcome + invoke +
    `<div class="section-heading"><h2>运行日志</h2>${btn("刷新", "refresh")}</div><pre class="execution-log">${e(events.filter(item => item.type === "log").map(item => item.payload.message).join("\n") || "暂无日志" )}</pre>`;
}

export function renderWorkflow(ctx) {
  if (ctx.path === "/train/new") return renderWizard(ctx);
  const title = ctx.path === "/projects" ? "训练项目" : ctx.path === "/api-keys" ? "API KEY管理" : titles[routes[ctx.path] || ctx.data.item?.kind || "train"];
  if (!ctx.workspace) return pageHeader(title) + workspaceRequired(ctx);
  if (isResultPage(ctx.path)) return renderResults(ctx);
  if (ctx.data.project) return renderProjectDetail(ctx);
  if (ctx.data.item) {
    if (ctx.data.item.kind === "train") return renderTrainingDetail(ctx, metricChart);
    return detail(ctx) + (ctx.data.item.kind === "service" ? renderCallHistory(ctx) : "");
  }
  if (ctx.path === "/projects") return renderProjectCatalog(ctx);
  if (ctx.path === "/api-keys") return renderKeys(ctx);
  const kind = routes[ctx.path] || "train", write = can(ctx, kind === "service" ? "services.write" : "training.write");
  const items = ctx.data.data || [];
  const selected = selectedEvaluations(ctx);
  const columns = kind === "service" ? ["空闲自动停止"] : kind === "evaluate" ? ["评估数据", "评估指标"] : ["准确率", "Macro F1", "Loss"];
  const rows = items.map(item => {
    const name = item.model_version ? `${item.model_name || ""} / ${item.model_version}` : item.model_name || "—";
    const row = [raw(link(item.name, `/runs/${item.id}`)), name, raw(tag(TASKS[item.task_type] || "—")),
      raw(badge(JOB_STATUS[item.status])), raw(tag(item.device_kind === "cuda" ? "GPU" : "CPU"))];
    if (kind === "service") row.push(idlePolicy(item));
    else if (kind === "evaluate") {
      const metrics = evaluationMetrics(item.result || {}, item.task_type);
      row.unshift(raw(`<input type="checkbox" name="ids" value="${e(item.id)}" aria-label="选择 ${e(item.name)}" ${selected.some(row => row.id === item.id) ? "checked" : ""} ${item.status === "succeeded" ? "" : "disabled"}/>`));
      row.push(item.dataset_name ? `${item.dataset_name} / v${item.dataset_number}` : "—",
        metrics.map(([label, value]) => `${label} ${value}`).join(" · ") || "—");
    } else row.push(...metricValues(item.result).map(([, value]) => value));
    return [...row, date(item.created_at)];
  });
  const add = write ? btn(kind === "train" ? "新建训练" : kind === "evaluate" ? "创建评估" : "部署服务", "workflow-new", kind, "primary") : "";
  const filters = taskFilter(ctx) + `<select class="select filter-select" data-query-filter="status" aria-label="任务状态">${options([["", "全部状态"], ...Object.entries(JOB_STATUS)], ctx.params?.get("status") || "")}</select>`;
  const results = table([...(kind === "evaluate" ? ["选择"] : []), "名称", "模型版本", "任务类型", "状态", "资源", ...columns, "创建时间"], rows);
  const versions = ctx.params?.getAll("model_version_id") || [];
  const scope = versions.length ? `<div class="heading-actions">${versions.map(id => tag("版本 " +
    (items.find(row => row.model_version_id === id)?.model_version || ctx.data.options?.models?.find(v => v.id === id)?.version || id))).join("")}${link("清除版本筛选", ctx.path)}</div>` : "";
  const compare = `<div class="toolbar"><div class="heading-actions"><button type="submit" class="btn btn-secondary" ${selected.length < 2 ? "disabled" : ""}>对比所选评估</button>` +
    (selected.length ? `<span aria-live="polite">已选 ${selected.length} / 6</span>${btn("清空选择", "workflow-clear-evaluations")}` : "") +
    `</div><span>选择同一数据版本、任务和配置的 2～6 项评估</span></div>` +
    (selected.length ? `<div class="evaluation-selected">${selected.map(row => btn(`${row.name} ×`, "workflow-remove-evaluation", row.id)).join("")}</div>` : "");
  return pageHeader(title, "", add) + scope + toolbar(ctx.q, filters, "搜索任务") +
    (kind === "evaluate" ? `<form data-form="evaluation-compare">${compare}${results}</form>` : results) + pager(ctx.data.pagination);
}

export function workflowDialog(modal, ctx) {
  const item = modal.item || {}, choices = ctx.data.options || { models: [], datasets: [] };
  if (modal.kind === "job-new" || modal.kind === "job-edit") {
    const kind = item.kind || "train";
    if (ctx.data.missingModelAccess) {
      return { title: "缺少模型权限", fields: '<div class="notice">请联系空间管理员开通模型读取权限。</div>', readOnly: true };
    }
    if (kind === "evaluate" && ctx.data.missingDatasetAccess) {
      return { title: "缺少数据集权限", fields: '<div class="notice">评估需要读取数据集，请联系空间管理员开通权限。</div>', readOnly: true };
    }
    const models = choices.models.filter(model => kind === "train" || model.status === "available");
    const model = item.model_version_id ? models.find(row => row.id === item.model_version_id) : models[0];
    if (!model && item.model_version_id) {
      return { title: "模型版本不可用", fields: '<div class="notice">指定模型版本不可用，请核对来源和归档状态。</div>', readOnly: true };
    }
    const deviceKind = item.device_kind || (model?.task_type === "llm_sft" ? "cuda" : "cpu");
    const config = { epochs: model?.task_type === "llm_sft" ? 1 : 5, batch_size: model?.task_type === "llm_sft" ? 1 : 8, learning_rate: model?.task_type === "llm_sft" ? 0.0002 : 0.01, validation_ratio: 0.2, seed: 42, max_length: 128, lora_rank: 4, ...(item.config || {}) };
    const resources = `<div class="live-field-grid">${select("设备", "device_kind", options([["cpu", "CPU"], ["cuda", "GPU"]], deviceKind), `data-resource-kind="${e(kind)}"`)}${select("节点", "node_id", nodeOptions(ctx.data.nodes || [], kind, deviceKind, item.node_id || ""))}</div>`;
    if (!model && kind !== "train") {
      return { title: "暂无可用权重", readOnly: true, fields: `<div class="notice">请先完成训练或上传权重。</div><fieldset disabled>${resources}</fieldset>` };
    }
    let fields = input("名称", "name", item.name || "", 'required maxlength="100"') +
      `<div class="live-field-grid">${select("模型版本", "model_version_id", options(models.map(m => [m.id, `${m.name} / ${m.version}`]), model?.id), "required data-job-model")}${kind === "service" ? "" : select("数据版本", "dataset_version_id", evaluationDataOptions(choices.datasets, model?.task_type, item.dataset_version_id), "required")}</div>` +
      `<div class="live-field-grid">${versionFinder("models", kind)}${kind === "service" ? "" : versionFinder("datasets", kind)}</div>` + resources;
    if (kind === "service") fields += input("空闲自动停止（分钟）", "idle_timeout_minutes", config.idle_timeout_minutes ?? "",
      'type="number" min="1" max="240" step="1" placeholder="1～240，留空关闭"') +
      `<div class="stack" data-inference-settings>${model?.trainer_id === "qwen-lora-v1" ? inferenceFields(config.inference || model.inference_suggestion) : ""}</div>`;
    if (kind === "train") fields += select("项目", "project_id", options([["", "未分组"], ...(ctx.data.projects || []).map(project => [project.id, project.name])], item.project_id || ctx.params?.get("project"))) +
      `<div class="section-heading"><h2>训练参数</h2></div><div class="live-field-grid">${[["epochs", "Epochs", 1, 100, 1], ["batch_size", "Batch size", 1, 64, 1], ["learning_rate", "Learning rate", 0.000001, 1, "any"], ["validation_ratio", "验证比例", 0.1, 0.5, 0.05], ["seed", "Seed", 0, 2147483647, 1], ["max_length", "最大长度", 32, 512, 1]].map(([key, title, min, max, step]) => input(title, key, config[key], `required type="number" min="${min}" max="${max}" step="${step}"`)).join("")}${select("LoRA rank", "lora_rank", options([[4, "4"], [8, "8"], [16, "16"]], config.lora_rank))}</div>`;
    fields += `<label class="live-check"><input type="checkbox" name="submit_now" checked />立即提交</label>`;
    return { title: modal.kind === "job-edit" ? "编辑草稿" : kind === "train" ? "新建训练" : kind === "evaluate" ? "创建评估" : "部署服务", fields, wide: true, submit: "保存" };
  }
  if (modal.kind === "job-stop") {
    const cancel = ["draft", "queued"].includes(item.status);
    const title = cancel ? "取消任务" : item.kind === "service" ? "停止服务" : "停止任务";
    const warning = item.kind === "service" && !cancel ? '<div class="notice">停止后将拒绝新请求，未完成调用可能失败。执行结束后释放设备。</div>' : "";
    return { title, fields: fieldsInfo([["任务", e(item.name)], ["当前状态", e(JOB_STATUS[item.status])]]) + warning, submit: title };
  }
  if (modal.kind === "job-priority") return { title: "调整排队优先级", fields: fieldsInfo([["任务", e(item.name)], ["当前优先级", e(item.priority ?? 0)]]) + input("新优先级（0-10，越大越优先）", "priority", item.priority ?? 0, 'required type="number" min="0" max="10" step="1"'), submit: "保存" };
  if (modal.kind === "call-result") return { title: item.status === "failed" ? "失败原因" : "推理结果", readOnly: true,
    fields: fieldsInfo([["请求 ID", e(item.id)], ["完成时间", e(date(item.completed_at))],
      ["等待与响应", item.elapsed_ms == null ? "—" : e(item.elapsed_ms) + " ms"]]) + renderPrediction(item) };
  if (modal.kind === "service-invoke") return { title: "调用测试", fields: item.snapshot?.task_type === "image_classification" ? input("图片", "image", "", 'type="file" accept="image/png,image/jpeg" required') :
    (item.config?.inference?.mode === "label" ? `<div class="heading-actions">${item.config.inference.labels.map(tag).join("")}</div>` : "") + `<div class="field"><label for="call-text">输入内容</label><textarea id="call-text" class="textarea" name="text" required maxlength="4096" rows="5"></textarea></div>`, submit: "发送" };
  if (modal.kind === "key-new") {
    const available = (ctx.data.services || []).filter(canIssueKey);
    const selected = ctx.params?.get("key_service");
    if (!available.length || (selected && !available.some(job => job.id === selected))) {
      return { title: "创建 API KEY", readOnly: true, fields: `<div class="notice">${selected ?
        "当前服务已结束或不可用，请切换服务。" : "请先部署一个服务。"}</div>${link("查看在线服务", "/services")}` };
    }
    const choices = available.map(job => [job.id, `${job.name} · ${JOB_STATUS[job.status] || job.status}`]);
    return { title: "创建 API KEY", fields: input("名称", "name", "", 'required maxlength="100"') +
      select("服务", "job_id", options([["", "请选择服务"], ...choices], selected), "required") +
      input("有效天数", "days", 30, 'type="number" min="1" max="365" required'), submit: "创建" };
  }
  if (modal.kind === "key-revoke") return { title: "撤销密钥", fields: fieldsInfo([["密钥名称", e(item.name)]]), submit: "撤销" };
  if (modal.kind === "key-rotate") return { title: "轮换密钥", fields: fieldsInfo([["密钥名称", e(item.name)], ["到期时间", date(item.expires_at)]]) + '<div class="notice">旧密钥将立即失效，新密钥仅展示一次。请先取回待处理结果，或稍后登录网页查看历史调用。</div>', submit: "确认轮换" };
  return null;
}

export async function saveWorkflow(api, modal, form, ctx) {
  const base = `/workspaces/${modal.workspaceId}`, item = modal.item || {};
  if (["job-new", "job-edit"].includes(modal.kind)) {
    const payload = Object.fromEntries(formFields.map(key => [key, form.get(key) || null]));
    payload.kind = item.kind || "train"; payload.config = item.config || {};
    if (payload.kind === "train") payload.config = Object.fromEntries(["epochs", "batch_size", "learning_rate", "validation_ratio", "seed", "max_length", "lora_rank"].map(key => [key, Number(form.get(key))]));
    if (payload.kind === "service") {
      const minutes = form.get("idle_timeout_minutes");
      payload.config = { ...payload.config, idle_timeout_minutes: minutes ? Number(minutes) : null, inference: form.has("inference_mode") ? { mode: form.get("inference_mode"), instruction: form.get("inference_instruction") || "",
        labels: form.get("inference_mode") === "label" ? String(form.get("inference_labels") || "").split(/\r?\n/).map(text => text.trim()).filter(Boolean) : [] } : null };
    }
    const result = (await api.request(`${base}/jobs${item.id ? `/${item.id}` : ""}`, { method: item.id ? "PATCH" : "POST", revision: item.revision, body: payload })).data;
    if (form.has("submit_now")) {
      // 提交失败时保留刚保存的草稿，重试应更新同一条作业。
      modal.item = result;
      await api.request(`${base}/jobs/${result.id}/submit`, { method: "POST", revision: result.revision });
    }
    return { destination: `/runs/${result.id}` };
  }
  if (modal.kind === "job-stop") { await api.request(`${base}/jobs/${item.id}/stop`, { method: "POST" }); return {}; }
  if (modal.kind === "job-priority") { await api.request(`${base}/jobs/${item.id}/priority`, { method: "PATCH", revision: item.revision, body: { priority: Number(form.get("priority")) } }); return {}; }
  if (modal.kind === "service-invoke") {
    let body = { text: form.get("text") };
    if (form.get("image")) {
      const file = form.get("image"); if (file.size > 1024 * 1024) throw new Error("图片不得超过 1 MiB");
      const encoded = await new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(reader.result.split(",")[1]); reader.onerror = reject; reader.readAsDataURL(file); });
      body = { image_base64: encoded };
    }
    const call = (await api.request(`${base}/jobs/${item.id}/calls`, { method: "POST", body })).data;
    if (ctx.path === `/runs/${item.id}` && ctx.workspace?.id === modal.workspaceId) {
      ctx.pendingCall = { id: call.id, workspaceId: modal.workspaceId, jobId: item.id };
      ctx.callResult = { job_id: item.id, workspaceId: modal.workspaceId, status: "pending" };
    }
    return {};
  }
  if (modal.kind === "key-new" || modal.kind === "key-rotate") {
    const rotate = modal.kind === "key-rotate";
    const url = base + "/service-keys" + (rotate ? `/${item.id}/rotate` : "");
    const body = rotate ? undefined : { name: form.get("name"), job_id: form.get("job_id"), days: Number(form.get("days")) };
    const epoch = ctx.epoch;
    const result = await api.request(url, { method: "POST", body });
    if (ctx.epoch !== epoch || ctx.path !== "/api-keys" || ctx.workspace?.id !== modal.workspaceId ||
        (ctx.ui && ctx.ui.modal !== modal)) return {};
    ctx.generatedKeyService = result.data.job_id || body?.job_id || item.job_id;
    ctx.generatedKeyId = result.data.id;
    ctx.generatedKeyWorkspace = modal.workspaceId;
    ctx.generatedKey = result.data.key;
    return ctx.generatedKeyService ? { destination: `/api-keys?key_service=${encodeURIComponent(ctx.generatedKeyService)}` } : {};
  }
  if (modal.kind === "key-revoke") {
    await api.request(base + `/service-keys/${item.id}/revoke`, { method: "POST" });
    if (!ctx.generatedKeyId || item.id === ctx.generatedKeyId) clearGeneratedKey(ctx);
    return {};
  }
  return null;
}

export async function workflowAction(action, id, { api, ctx, openModal, render, navigate, load, toast }) {
  if (!action.startsWith("workflow-")) return false;
  const job = ctx.data.item;
  if (action === "workflow-compare-versions") await openVersionComparison(api, ctx, openModal);
  if (action === "workflow-clear-evaluations") { ctx.evaluationSelection = null; render(); }
  if (action === "workflow-remove-evaluation") { selectEvaluation(ctx, id, false); render(); }
  if (action === "workflow-new") id === "train" ? navigate("/train/new") : openModal("job-new", { kind: id, model_version_id: ctx.params?.getAll("model_version_id").length === 1 ? ctx.params.get("model_version_id") : null });
  if (action === "workflow-edit") job.kind === "train" ? navigate(`/train/new?edit=${job.id}`) : openModal("job-edit", job);
  if (action === "workflow-stop") openModal("job-stop", job);
  if (action === "workflow-priority") openModal("job-priority", job);
  if (action === "workflow-submit") {
    const model = ctx.data.options?.models.find(item => item.id === job.model_version_id);
    if (job.kind === "service" && !job.config.inference && (job.snapshot?.trainer_id === "qwen-lora-v1" || model?.trainer_id === "qwen-lora-v1")) { openModal("job-edit", job); return true; }
    await api.request(`/workspaces/${ctx.workspace.id}/jobs/${id}/submit`, { method: "POST", revision: job.revision }); await load();
  }
  if (action === "workflow-retry") { const result = (await api.request(`/workspaces/${ctx.workspace.id}/jobs/${id}/retry`, { method: "POST" })).data; navigate(result.kind === "train" ? `/train/new?edit=${result.id}` : `/runs/${result.id}`); }
  if (action === "workflow-deploy" || action === "workflow-evaluate") openModal("job-new", { kind: action === "workflow-deploy" ? "service" : "evaluate", model_version_id: id, device_kind: job.device_kind });
  if (action === "workflow-invoke") openModal("service-invoke", job);
  if (action === "workflow-call-result") {
    const row = ctx.data.callHistory?.data.find(item => item.id === id);
    if (!row?.is_mine || row.status === "pending" || !can(ctx, "services.invoke")) return true;
    const epoch = ctx.epoch;
    const call = (await api.request(`/workspaces/${ctx.workspace.id}/calls/${encodeURIComponent(id)}`)).data;
    if (epoch !== ctx.epoch || ctx.ui?.modal || call.job_id !== job.id || call.id !== id) return true;
    const { status, result, completed_at, elapsed_ms } = call;
    openModal("call-result", { id, status, result, completed_at, elapsed_ms });
  }
  if (action === "workflow-revoke-key") openModal("key-revoke", ctx.data.data.find(item => item.id === id));
  if (action === "workflow-rotate-key") openModal("key-rotate", ctx.data.data.find(item => item.id === id));
  if (action === "workflow-copy-key") { await navigator.clipboard.writeText(ctx.generatedKey); toast("已复制"); }
  if (action === "workflow-hide-key") { clearGeneratedKey(ctx); render(); }
  return true;
}

export function workflowModelChanged(form, ctx) {
  const selected = currentModel(form, ctx);
  resetDatasetFinder(form);
  if (form.elements.dataset_version_id) form.elements.dataset_version_id.innerHTML = evaluationDataOptions(ctx.data.options?.datasets || [], selected?.task_type);
  const inference = form.querySelector("[data-inference-settings]");
  if (inference) inference.innerHTML = selected?.trainer_id === "qwen-lora-v1" ? inferenceFields(selected.inference_suggestion) : "";
  if (selected?.task_type === "llm_sft") {
    form.elements.device_kind.value = "cuda";
    syncResourceNodes(form.elements.device_kind, ctx.data.nodes || []);
    for (const [key, value] of Object.entries({ epochs: 1, batch_size: 1, learning_rate: 0.0002 })) if (form.elements[key]) form.elements[key].value = value;
  }
}

export function workflowOutputModeChanged(form) {
  const classify = form.elements.inference_mode.value === "label";
  form.querySelector("[data-inference-labels]").hidden = !classify;
  form.elements.inference_labels.required = classify;
  form.elements.inference_instruction.required = classify;
}
