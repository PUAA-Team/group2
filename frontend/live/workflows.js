import { badge, btn, can, date, dsJobHero, dsPageHeader, e, fieldsInfo, icon, input, jobDuration, link, options, pageHeader, pager, raw, sectionCard, select, stallBanner, stallChip, tableBare, tag, TASKS, toolbar, workspaceRequired } from "./components.js?v=stage57-10";
import { renderProjectCatalog, taskFilter } from "./catalog.js?v=stage57-10";
import { autoRefreshControl } from "./auto-refresh.js";
import { renderTrainingDetail, failureSummaryCard } from "./job-detail.js?v=stage57-10";
import { renderWizard } from "./training-wizard.js?v=stage57-10";
import { isResultPage, loadResults, renderResults, renderCallHistory, renderEvaluationReport } from "./results.js?v=stage57-10";
import { reviewButton } from './governance.js?v=stage57-10';
import { renderProjectDetail } from './projects.js?v=stage57-10';
import { renderKeys } from './key-management.js?v=stage57-10';
import { mockNodeHintText, nodeOptions, syncResourceNodes } from "./resource-options.js?v=stage57-10";

const routes = { "/runs": "train", "/admin/jobs": "train", "/evaluation": "evaluate", "/services": "service" };
const titles = { train: "训练任务", evaluate: "模型评估", service: "在线服务" };
export const JOB_STATUS = { draft: "草稿", queued: "排队中", preparing: "准备中", running: "运行中", ready: "运行中", stopping: "停止中", stopped: "已停止", cancelled: "已取消", succeeded: "已完成", failed: "失败" };
const ended = ["cancelled", "stopped", "succeeded", "failed"];
export const isWorkflowPage = path => isResultPage(path) || !!routes[path] || path === "/train/new" || path === "/projects" || path === "/api-keys" || /^\/(runs|projects)\/[^/]+$/.test(path);
const formFields = ["name", "model_version_id", "dataset_version_id", "project_id", "device_kind", "node_id"];

function inferenceFields(profile = {}) {
  const labels = profile.labels || [], mode = profile.mode || "generate";
  return select("输出方式", "inference_mode", options([["label", "标签分类"], ["generate", "自由生成"]], mode), "data-inference-mode") +
    `<div class="field"><label for="inference-instruction">任务指令</label><textarea id="inference-instruction" class="textarea" name="inference_instruction" maxlength="2048" rows="3" ${mode === "label" ? "required" : ""}>${e(profile.instruction || "")}</textarea></div>` +
    `<div class="field" data-inference-labels ${mode === "label" ? "" : "hidden"}><label for="inference-labels">输出标签</label><textarea id="inference-labels" class="textarea" name="inference_labels" rows="3" ${mode === "label" ? "required" : ""}>${e(labels.join("\n"))}</textarea></div>`;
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
    const filters = new URLSearchParams({ status: ctx.params.get('key_status') || 'all' });
    if (ctx.params.get('key_service')) filters.set('job_id', ctx.params.get('key_service'));
    data = await api.request(`${base}/service-keys?${filters}`, { signal });
    data.services = await api.all(`${base}/jobs?kind=service`, signal);
  }
  else {
    const filters = new URLSearchParams();
    for (const key of ["status", "device_kind", "task_type", "sort", "failure_type", "mock", "stalled"]) if (ctx.params?.get(key)) filters.set(key, ctx.params.get(key));
    data = await api.request(`${base}/jobs?kind=${routes[ctx.path] || "train"}&${query}&${filters}${ctx.params?.get("project") ? `&project_id=${encodeURIComponent(ctx.params.get("project"))}` : ""}`, { signal });
    // 失败原因聚合与列表同页加载：接口失败不阻塞列表（后端与前端同版发布时恒有该接口）。
    try { data.failureSummary = (await api.request(`${base}/jobs/failure-summary?kind=${routes[ctx.path] || "train"}`, { signal })).data; } catch { data.failureSummary = null; }
  }
  const editable = ["training.write", "services.write"].some(action => can(ctx, action));
  if (editable) {
    data.options = can(ctx, "models.read") && can(ctx, "datasets.read") ? (await api.request(`${base}/job-options`, { signal })).data : { models: [], datasets: [] };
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

export function metricChart(events, names, title, note) {
  const rows = events.filter(item => item.type === "metric").map(item => item.payload);
  const values = rows.flatMap(row => names.map(key => row[key]).filter(Number.isFinite));
  if (!values.length) return `<section class="execution-chart"><h2>${e(title)}</h2><div class="empty-state">暂无指标</div></section>`;
  const max = Math.max(...values, 0.01) * 1.12, min = Math.min(0, ...values), width = 600, height = 210;
  const colors = ["#176bc1", "#198a71"];
  // 图表头下方给出最新一轮各曲线数值，读图不用再逐点悬停估算。
  const latest = rows.at(-1);
  const summary = names.map(key => Number.isFinite(latest[key]) ? `${key} ${latest[key].toFixed(4)}` : null).filter(Boolean).join(" · ");
  const summaryHtml = summary ? `<div class="chart-summary">最新${latest.epoch == null ? "" : `（Epoch ${e(latest.epoch)}）`}：${e(summary)}</div>` : "";
  const lines = names.map((key, index) => {
    const points = rows.map((row, position) => Number.isFinite(row[key]) ? `${52 + position / Math.max(1, rows.length - 1) * 522},${177 - (row[key] - min) / (max - min) * 148}` : null).filter(Boolean).join(" ");
    return `<polyline fill="none" stroke="${colors[index]}" stroke-width="2.4" points="${points}"/>` + rows.map((row, position) => Number.isFinite(row[key]) ? `<circle cx="${52 + position / Math.max(1, rows.length - 1) * 522}" cy="${177 - (row[key] - min) / (max - min) * 148}" r="3.2" fill="${colors[index]}"><title>Epoch ${e(row.epoch)} · ${e(key)} ${e(row[key])}</title></circle>` : "").join("");
  }).join("");
  return `<section class="execution-chart"><div class="section-heading"><h2>${e(title)}</h2><div class="heading-actions">${names.map((name, i) => `<span class="chart-legend" data-palette="metric" data-line="${i}">${e(name)}</span>`).join("")}${note ? tag(note) : ""}</div></div>${summaryHtml}<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${e(title)}">${[0, 1, 2, 3].map(i => `<line x1="52" y1="${29 + i * 49.3}" x2="574" y2="${29 + i * 49.3}" stroke="#e6eaf0"/><text x="43" y="${34 + i * 49.3}" text-anchor="end">${(max - (max - min) * i / 3).toFixed(2)}</text>`).join("")}${lines}<text x="52" y="203">Epoch ${e(rows[0].epoch)}</text><text x="574" y="203" text-anchor="end">${e(rows.at(-1).epoch)}</text></svg></section>`;
}

function detail(ctx) {
  const job = ctx.data.item, write = can(ctx, job.kind === "service" ? "services.write" : "training.write");
  const actions = (job.status === "draft" && write ? btn("编辑草稿", "workflow-edit", job.id) + btn("提交", "workflow-submit", job.id, "primary") : "") +
    (job.status === "queued" && can(ctx, "resources.manage") ? btn("调整优先级", "workflow-priority", job.id) : "") +
    (!ended.includes(job.status) && write ? btn(job.status === "draft" || job.status === "queued" ? "取消任务" : "停止", "workflow-stop", job.id, "secondary", job.status === "stopping") : "") +
    (ended.includes(job.status) && write ? btn("重跑", "workflow-retry", job.id) : "") + (write ? btn("克隆", "workflow-clone", job.id) : "") + reviewButton(ctx, job) + autoRefreshControl(ctx);
  const result = job.result || {}, events = ctx.data.events || [];
  const languageModel = job.snapshot?.task_type === "llm_sft";
  const source = ctx.data.options?.models.find(item => item.id === job.model_version_id);
  const dataset = ctx.data.options?.datasets.find(item => item.id === job.dataset_version_id);
  // 58-3：详情页头下方的 dsMetaGrid 改为 dsJobHero——左侧状态徽标 + 事实行
  // （任务类型 · 模型 / 数据版本 · 设备 · 优先级 · 创建时间），右侧已完成
  // 时给准确率/F1/Loss 三个大数字；页头副标题并入 hero，不再单独渲染。
  const facts = [TASKS[job.snapshot?.task_type || source?.task_type] || "待提交",
    source ? `${source.name} / ${source.version}` : job.model_version_id,
    dataset ? `${dataset.name} / v${dataset.number}` : job.dataset_version_id || "—",
    job.device_kind === "cuda" ? "GPU" : "CPU", `优先级 ${job.priority ?? 0}`, date(job.created_at)];
  if (job.kind === "service" && (job.snapshot?.trainer_id === "qwen-lora-v1" || source?.trainer_id === "qwen-lora-v1")) {
    facts.push(`输出方式：${job.config.inference?.mode === "label" ? "标签分类" : "自由生成"}`);
    if (job.config.inference?.mode === "label") facts.push(`输出标签：${job.config.inference.labels.join(" / ")}`);
  }
  const numbers = job.status === "succeeded" ? metricValues(result).filter(([, value]) => value !== "—") : [];
  const hero = dsJobHero(badge(JOB_STATUS[job.status]), e(facts.join(" · ")), numbers);
  const configuration = sectionCard("训练配置", fieldsInfo([["Epochs", e(job.config.epochs)], ["Batch size", e(job.config.batch_size)], ["Learning rate", e(job.config.learning_rate)], ["验证比例", e(job.config.validation_ratio)], ["Seed", e(job.config.seed)], ...(job.snapshot?.trainer_id === "qwen-lora-v1" ? [["最大长度", e(job.config.max_length)], ["LoRA rank", e(job.config.lora_rank)]] : [])]));
  const outcomeActions = `${job.artifact_sha256 ? `<a class="btn btn-secondary" href="/api/v1/workspaces/${e(ctx.workspace.id)}/jobs/${e(job.id)}/artifact">下载产物</a>` : ""}${job.output_model_version_id && can(ctx, "training.write") ? btn("创建评估", "workflow-evaluate", job.output_model_version_id) : ""}${job.output_model_version_id && can(ctx, "services.write") ? btn("部署服务", "workflow-deploy", job.output_model_version_id, "primary") : ""}`;
  const outcome = job.status === "succeeded" ? sectionCard("执行结果", fieldsInfo([...metricValues(result).map(([key, value]) => [key, e(value)]), ...["samples", "training_samples", "validation_samples", "response_tokens", "perplexity"].filter(key => result[key] !== undefined).map(key => [({ samples: "样本数", training_samples: "训练样本", validation_samples: "验证样本", response_tokens: "响应 Token", perplexity: "困惑度" })[key], e(Number(result[key]).toFixed(key === "perplexity" ? 3 : 0))])]) +
    (result.confusion_matrix ? `<div class="section-heading"><h2>混淆矩阵</h2>${tag("行：实际 / 列：预测")}</div>` + tableBare(["类别", ...result.labels], result.confusion_matrix.map((row, i) => [result.labels[i], ...row])) : ""), outcomeActions) : "";
  const prediction = ctx.callResult?.job_id === job.id ? ctx.callResult.result : null;
  const predictionHtml = prediction?.label ? fieldsInfo([["分类结果", tag(prediction.label)]]) : prediction ? `<pre class="execution-output">${e(typeof prediction.text === "string" ? prediction.text : JSON.stringify(prediction, null, 2))}</pre>` : "";
  const invoke = job.kind === "service" && can(ctx, "services.invoke") ? sectionCard("调用测试", predictionHtml, btn("发送请求", "workflow-invoke", job.id, "primary", job.status !== "ready")) : "";
  // 58-3：详情页头副标题并入 hero 事实行（见上），执行结果/调用测试/
  // 训练配置/运行日志/指标明细/模型产物仍各自进 sectionCard，版式不变。
  return `<div class="breadcrumb"><a href="#${job.kind === "train" ? "/runs" : job.kind === "service" ? "/services" : "/evaluation"}">${titles[job.kind]}</a><span>/</span>${e(job.name)}</div>` + dsPageHeader(job.name, "", actions) +
    hero + (job.queue_reason ? `<div class="notice">${e(job.queue_reason)}</div>` : "") + stallBanner(job) +
    (job.status === "failed" && job.failure ? failureSummaryCard(job) : "") +
    (job.error ? `<div class="notice notice-danger" role="alert">${e(job.error)}</div>` : "") + outcome + invoke +
    (job.kind === "train" ? `<div class="execution-charts ${languageModel ? "execution-single-chart" : ""}">${metricChart(events, ["loss", "val_loss"], "Loss")}${languageModel ? "" : metricChart(events, ["accuracy", "val_accuracy"], "准确率")}</div>${configuration}` : "") +
    sectionCard("运行日志", `<pre class="execution-log">${e(events.filter(item => item.type === "log").map(item => item.payload.message).join("\n") || "暂无日志" )}</pre>`, btn("刷新", "refresh"), false);
}

function failureGroupLink(ctx, group, href, active) {
  return `<a href="${href}"${active ? ` class="is-active" aria-current="true"` : ""} title="${e(group.latest_error || "无错误文本")}"><span>${e(group.error_label)}</span><strong>${group.count} 次</strong><span>首次出现 ${date(group.first_seen_at)}</span>${group.latest_error ? `<span class="live-source">${e(group.latest_error)}</span>` : ""}</a>`;
}

export function failureSummaryStrip(ctx) {
  const summary = ctx.data.failureSummary;
  if (!summary || !summary.total_failed) return "";
  const activeType = ctx.params?.get("failure_type") || "";
  const mockOnly = ctx.params?.get("mock") === "true";
  const groups = summary.groups.map(group => {
    // 真实分组代表（类型 X，mock=false）：类型与 mock 同时匹配才高亮；
    // 点击时保留当前已选的 mock=true，进组合筛选；已选中时再点一次回到仅失败状态筛选。
    const active = activeType === group.error_type && !mockOnly;
    const href = active ? `#${e(ctx.path)}?status=failed`
      : `#${e(ctx.path)}?status=failed&failure_type=${encodeURIComponent(group.error_type)}${mockOnly ? "&mock=true" : ""}`;
    return failureGroupLink(ctx, group, href, active);
  }).join("");
  // mock 组代表（mock=true）：mock=true 且未选类型、或所选类型恰为 mock 组
  // 自身的类型（error_type 为 "mock"，实际筛选里不会出现）时高亮；点击时
  // 保留当前已选的 failure_type，进组合筛选；已选中时再点一次回到仅失败
  // 状态筛选；无 mock 失败作业时后端返回 null，不渲染。
  const mockGroup = summary.mock_group;
  const mockActive = mockOnly && (activeType === "" || activeType === mockGroup?.error_type);
  const mockHref = mockActive ? `#${e(ctx.path)}?status=failed`
    : `#${e(ctx.path)}?status=failed${activeType ? `&failure_type=${encodeURIComponent(activeType)}` : ""}&mock=true`;
  const mockHtml = mockGroup ? failureGroupLink(ctx, mockGroup, mockHref, mockActive) : "";
  // 组合态/单筛选态下给一键回到仅失败状态筛选的入口（stage 47-2，46-2
  // 残留）：任一分组链接被点中后都会带上筛选参数，组合态下两处链接都指向
  // 组合态本身；标题行追加“仅失败任务”链接（?status=failed，不带任何筛
  // 选参数），未选任何筛选时不出现。
  const resetHtml = (activeType || mockOnly) ? `<a class="entity-link" href="#${e(ctx.path)}?status=failed">仅失败任务</a>` : "";
  // 标题行计数（stage 47-5，45-3 残留）：有 mock 失败作业时总数里含演示作业，
  // 追加“其中真实 Y 个”加以区分；无 mock 失败时 real_failed 等于总数，不重复；
  // 旧响应缺 real_failed 字段时回落只显示总数。
  const realFailed = summary.real_failed;
  const countHtml = typeof realFailed === "number" && realFailed < summary.total_failed
    ? `<span>${summary.total_failed} 个失败任务（其中真实 ${realFailed} 个）</span>`
    : `<span>${summary.total_failed} 个失败任务</span>`;
  // 58-3：失败原因分组条由 sectionCard 里的横向平铺卡片改为无框 chip 行——
  // 标题行（失败原因 + 计数 + “仅失败任务”入口）与 chips 列表上下排布，
  // 每组为一行内联 chip（标签 + 次数 + 首次出现，悬停看最近错误）；分组
  // 链接 href / 高亮 / 组合筛选口径（45-3/46-2/47-2/47-5）一律不变，
  // aria-label 仍为“失败原因汇总”（24-5 测试钉住该口径）。
  const chips = `<div class="ds-failure-chips-list" aria-label="失败原因汇总">${groups}${mockHtml}</div>`;
  return `<section class="ds-failure-chips"><div class="ds-failure-chips-head"><h2>失败原因</h2>${countHtml}${resetHtml}</div>${chips}</section>`;
}

export function renderWorkflow(ctx) {
  if (ctx.path === "/train/new") return renderWizard(ctx);
  const title = ctx.path === "/projects" ? "训练项目" : ctx.path === "/api-keys" ? "API KEY管理" : titles[routes[ctx.path] || ctx.data.item?.kind || "train"];
  if (!ctx.workspace) return pageHeader(title) + workspaceRequired(ctx);
  if (isResultPage(ctx.path)) return renderResults(ctx);
  if (ctx.data.project) return renderProjectDetail(ctx);
  if (ctx.data.item) return ctx.data.item.kind === "train" ? renderTrainingDetail(ctx, metricChart) : detail(ctx) + (ctx.data.item.kind === "service" ? renderCallHistory(ctx) : renderEvaluationReport(ctx) + (ctx.data.item.status === "succeeded" && can(ctx, "datasets.read") ? link("错误样本", `/evaluation/errors/${ctx.data.item.id}`) : ''));
  if (ctx.path === "/projects") return renderProjectCatalog(ctx);
  if (ctx.path === "/api-keys") return renderKeys(ctx);
  const kind = routes[ctx.path] || "train", write = can(ctx, kind === "service" ? "services.write" : "training.write");
  // 58-3：十二列表格改为行列表（与 58-2 总览页最近训练同款状态点行，
  // 但更密：每行两行信息 + 右侧指标区）。行结构：状态点 + 名称（超长
  // 省略悬停查看，mock 徽标仍紧跟名称链接之后、47-4 口径不变）+ 元数据
  // 行（任务类型 · 模型 · 数据集 · 设备 · 创建时间）；右侧为指标区
  // （已完成作业给准确率/F1/Loss 三数，未完成只给耗时 + 状态徽标），
  // 运行中行状态点走 is-running 脉冲；筛选、空态、分页口径不变。
  const jobDotClass = { running: "is-running", preparing: "is-running", stopping: "is-running", succeeded: "is-ok", failed: "is-bad" };
  const jobRow = item => {
    const metrics = metricValues(item.result).filter(([, value]) => value !== "—");
    const meta = [TASKS[item.task_type] || "—", item.model_name || "—",
      item.dataset_name ? `${item.dataset_name}${item.dataset_number ? ` / v${item.dataset_number}` : ""}` : "—",
      item.device_kind === "cuda" ? "GPU" : "CPU", date(item.created_at)].join(" · ");
    const checkbox = kind === "evaluate"
      ? `<input type="checkbox" name="ids" value="${e(item.id)}" aria-label="选择 ${e(item.name)}" ${item.status === "succeeded" ? "" : "disabled"}/>`
      : kind === "train"
        ? `<input type="checkbox" name="job_ids" value="${e(item.id)}" aria-label="选择 ${e(item.name)}"/>` : "";
    return `<li class="ds-job-row ${jobDotClass[item.status] || "is-idle"}">${checkbox}<span class="ds-job-row-dot" aria-hidden="true"></span>` +
      `<div class="ds-job-row-body"><div class="ds-job-row-title"><span class="live-source" title="${e(item.name)}">${link(item.name, `/runs/${item.id}`)}</span>${item.is_mock || item.result?.mock ? badge("演示数据") : ""}</div>` +
      `<div class="ds-job-row-meta">${e(meta)}</div></div>` +
      `<div class="ds-job-row-side">${metrics.length ? `<div class="ds-job-row-metrics">${metrics.map(([label, value]) => `<span>${e(label)} <strong>${e(value)}</strong></span>`).join("")}</div>` : ""}` +
      `<div class="ds-job-row-status"><span class="job-duration">${jobDuration(item)}</span>${badge(JOB_STATUS[item.status])}${stallChip(item)}${write ? btn("克隆", "workflow-clone", item.id) : ""}</div></div></li>`;
  };
  const emptyByKind = { train: "暂无训练任务", evaluate: "暂无评估任务", service: "暂无在线服务" };
  const stalledOnly = ctx.params?.get("stalled") === "true";
  const hasFilter = ctx.q || ["status", "device_kind", "task_type", "project", "failure_type", "mock", "stalled"].some(key => ctx.params?.get(key));
  const emptyText = stalledOnly ? "没有停滞的作业" : hasFilter ? "没有符合筛选条件的任务" : emptyByKind[kind];
  const rowsHtml = (ctx.data.data || []).length
    ? `<ul class="ds-job-rows">${(ctx.data.data || []).map(jobRow).join("")}</ul>`
    : `<div class="empty-state"><div class="empty-icon">${icon("data", 24)}</div><h3>${e(emptyText)}</h3></div>`;
  const add = write ? btn(kind === "train" ? "新建训练" : kind === "evaluate" ? "创建评估" : "部署服务", "workflow-new", kind, "primary") : "";
  const filters = taskFilter(ctx) + `<select class="select filter-select" data-query-filter="status" aria-label="任务状态">${options([["", "全部状态"], ...Object.entries(JOB_STATUS)], ctx.params?.get("status") || "")}</select>` +
    `<select class="select filter-select" data-query-filter="device_kind" aria-label="设备">${options([["", "全部设备"], ["cpu", "CPU"], ["cuda", "GPU"]], ctx.params?.get("device_kind") || "")}</select>` +
    `<select class="select filter-select" data-query-filter="mock" aria-label="来源">${options([["", "全部来源"], ["false", "真实"], ["true", "演示"]], ctx.params?.get("mock") || "")}</select>` +
    ((ctx.data.projects || []).length ? `<select class="select filter-select" data-query-filter="project" aria-label="训练项目">${options([["", "全部项目"], ...(ctx.data.projects || []).map(project => [project.id, project.name])], ctx.params?.get("project") || "")}</select>` : "") +
    `<select class="select filter-select" data-query-filter="sort" aria-label="排序">${options([["newest", "最新在前"], ["oldest", "最早在前"]], ctx.params?.get("sort") || "newest")}</select>` +
    // 57-10：仅看停滞开关——停滞口径只覆盖训练/评估（57-9），服务页不展示；
    // 勾选写 stalled=true，取消则去掉该参数（events.js 的 data-stalled-filter 分支）。
    (kind === "service" ? "" : `<label class="filter-stalled-only"><input type="checkbox" data-stalled-filter ${stalledOnly ? "checked" : ""} />仅看停滞</label>`);
  // 56-3：列表页头改走 dsPageHeader，副标题给出任务总数；58-3：筛选行
  // 收进 .ds-filter-bar 白底横条（56-5 同款），表格改为行列表。
  const total = ctx.data.pagination?.total;
  const subtitle = total == null ? "" : { train: `共 ${total} 个训练任务`, evaluate: `共 ${total} 个评估任务`, service: `共 ${total} 个在线服务` }[kind];
  const listBody = kind === "evaluate" ? `<form data-form="evaluation-compare"><div class="ds-job-compare-bar"><button type="submit" class="btn btn-secondary">对比所选评估</button><span>勾选两条已完成的评估进行对比</span></div>${rowsHtml}</form>`
    : kind === "train" ? `<form data-form="job-compare"><div class="ds-job-compare-bar"><button type="submit" class="btn btn-secondary">对比所选作业</button><span>勾选两条训练作业进行对比</span></div>${rowsHtml}</form>` : rowsHtml;
  return dsPageHeader(title, subtitle, add) + `<div class="ds-filter-bar">${toolbar(ctx.q, filters, "搜索任务")}</div>` + failureSummaryStrip(ctx) + listBody + pager(ctx.data.pagination);
}

export function workflowDialog(modal, ctx) {
  const item = modal.item || {}, choices = ctx.data.options || { models: [], datasets: [] };
  if (modal.kind === "job-new" || modal.kind === "job-edit") {
    const kind = item.kind || "train";
    const models = choices.models.filter(model => kind === "train" || model.status === "available");
    const model = models.find(model => model.id === item.model_version_id) || models[0];
    const deviceKind = item.device_kind || (model?.task_type === "llm_sft" ? "cuda" : "cpu");
    const config = { epochs: model?.task_type === "llm_sft" ? 1 : 5, batch_size: model?.task_type === "llm_sft" ? 1 : 8, learning_rate: model?.task_type === "llm_sft" ? 0.0002 : 0.01, validation_ratio: 0.2, seed: 42, max_length: 128, lora_rank: 4, ...(item.config || {}) };
    // 演示节点提示（stage 51-3）：显式指定 mock 节点且设备为 cuda 时，提交前即提示结果为演示数据；与新建训练向导同一口径，改选节点/设备时由 change 联动实时刷新显隐。
    const mockHint = mockNodeHintText(ctx.data.nodes || [], item.node_id || "", deviceKind);
    let fields = input("名称", "name", item.name || "", 'required maxlength="100"') +
      `<div class="live-field-grid">${select("模型版本", "model_version_id", options(models.map(m => [m.id, `${m.name} / ${m.version}`]), model?.id), "required data-job-model")}${kind === "service" ? "" : select("数据版本", "dataset_version_id", options(choices.datasets.filter(data => data.task_type === model?.task_type).map(data => [data.id, `${data.name} / v${data.number}`]), item.dataset_version_id), "required")}</div>` +
      `<div class="live-field-grid">${select("设备", "device_kind", options([["cpu", "CPU"], ["cuda", "GPU"]], deviceKind), `data-resource-kind="${e(kind)}"`)}${select("节点", "node_id", nodeOptions(ctx.data.nodes || [], kind, deviceKind, item.node_id || ""))}</div>` +
      `<div class="notice" data-mock-node-hint ${mockHint ? "" : "hidden"}>${e(mockHint)}</div>`;
    if (kind === "service") fields += `<div class="stack" data-inference-settings>${model?.trainer_id === "qwen-lora-v1" ? inferenceFields(config.inference || model.inference_suggestion) : ""}</div>`;
    if (kind === "train") fields += select("项目", "project_id", options([["", "未分组"], ...(ctx.data.projects || []).map(project => [project.id, project.name])], item.project_id || ctx.params?.get("project"))) +
      // 58-7 作业新建/编辑弹窗补 inline 提示（56-3 残留：只覆盖了向导页）：
      // 与向导 parameterFields 同口径——输入框带 data-param-range、其后
      // 跟 data-param-hint 的 .field-hint，events.js 的全局 input 监听
      // 实时调用 validateParamValue 校验（56-3/53-4 口径），空值不提示，
      // 提交仍走原生 reportValidity()。
      `<div class="section-heading"><h2>训练参数</h2></div><div class="live-field-grid">${[["epochs", "Epochs", 1, 100, 1], ["batch_size", "Batch size", 1, 64, 1], ["learning_rate", "Learning rate", 0.000001, 1, "any"], ["validation_ratio", "验证比例", 0.1, 0.5, 0.05], ["seed", "Seed", 0, 2147483647, 1], ["max_length", "最大长度", 32, 512, 1]].map(([key, title, min, max, step]) => `<div class="field"><label for="live-${e(key)}">${e(title)}</label><input id="live-${e(key)}" class="input" name="${e(key)}" value="${e(config[key])}" required type="number" min="${min}" max="${max}" step="${step}" data-param-range="${e(key)}" /><span class="field-hint" data-param-hint="${e(key)}" hidden></span></div>`).join("")}${select("LoRA rank", "lora_rank", options([[4, "4"], [8, "8"], [16, "16"]], config.lora_rank))}</div>`;
    fields += `<label class="live-check"><input type="checkbox" name="submit_now" checked />立即提交</label>`;
    return { title: modal.kind === "job-edit" ? "编辑草稿" : kind === "train" ? "新建训练" : kind === "evaluate" ? "创建评估" : "部署服务", fields, wide: true, submit: "保存" };
  }
  if (modal.kind === "job-stop") return { title: "停止任务", fields: fieldsInfo([["任务", e(item.name)], ["当前状态", e(JOB_STATUS[item.status])]]), submit: "确认" };
  if (modal.kind === "job-priority") return { title: "调整排队优先级", fields: fieldsInfo([["任务", e(item.name)], ["当前优先级", e(item.priority ?? 0)]]) + input("新优先级（0-10，越大越优先）", "priority", item.priority ?? 0, 'required type="number" min="0" max="10" step="1"'), submit: "保存" };
  if (modal.kind === "service-invoke") return { title: "调用测试", fields: item.snapshot?.task_type === "image_classification" ? input("图片", "image", "", 'type="file" accept="image/png,image/jpeg" required') :
    (item.config?.inference?.mode === "label" ? `<div class="heading-actions">${item.config.inference.labels.map(tag).join("")}</div>` : "") + `<div class="field"><label for="call-text">输入内容</label><textarea id="call-text" class="textarea" name="text" required maxlength="4096" rows="5"></textarea></div>`, submit: "发送" };
  if (modal.kind === "key-new") return { title: "创建 API KEY", fields: input("名称", "name", "", 'required maxlength="100"') + select("服务", "job_id", options((ctx.data.services || []).map(job => [job.id, job.name])), "required") + input("有效天数", "days", 30, 'type="number" min="1" max="365" required'), submit: "创建" };
  if (modal.kind === "key-revoke") return { title: "撤销密钥", fields: fieldsInfo([["密钥名称", e(item.name)]]), submit: "撤销" };
  if (modal.kind === "key-rotate") return { title: "轮换密钥", fields: fieldsInfo([["密钥名称", e(item.name)], ["到期时间", date(item.expires_at)]]) + '<div class="notice">确认后旧密钥立即失效，新密钥仅展示一次。</div>', submit: "确认轮换" };
  return null;
}

export async function saveWorkflow(api, modal, form, ctx) {
  const base = `/workspaces/${modal.workspaceId}`, item = modal.item || {};
  if (["job-new", "job-edit"].includes(modal.kind)) {
    const payload = Object.fromEntries(formFields.map(key => [key, form.get(key) || null]));
    payload.kind = item.kind || "train"; payload.config = item.config || {};
    if (payload.kind === "train") payload.config = Object.fromEntries(["epochs", "batch_size", "learning_rate", "validation_ratio", "seed", "max_length", "lora_rank"].map(key => [key, Number(form.get(key))]));
    if (payload.kind === "service") {
      payload.config = { ...payload.config, inference: form.has("inference_mode") ? { mode: form.get("inference_mode"), instruction: form.get("inference_instruction") || "",
        labels: form.get("inference_mode") === "label" ? String(form.get("inference_labels") || "").split(/\r?\n/).map(text => text.trim()).filter(Boolean) : [] } : null };
    }
    const result = (await api.request(`${base}/jobs${item.id ? `/${item.id}` : ""}`, { method: item.id ? "PATCH" : "POST", revision: item.revision, body: payload })).data;
    if (form.has("submit_now")) await api.request(`${base}/jobs/${result.id}/submit`, { method: "POST", revision: result.revision });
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
    ctx.pendingCall = { id: call.id, workspaceId: modal.workspaceId, jobId: item.id }; ctx.callResult = { ...call, result: { 状态: "等待推理" } };
    return {};
  }
  if (modal.kind === "key-new") { ctx.generatedKey = (await api.request(base + "/service-keys", { method: "POST", body: { name: form.get("name"), job_id: form.get("job_id"), days: Number(form.get("days")) } })).data.key; return {}; }
  if (modal.kind === "key-revoke") { await api.request(base + `/service-keys/${item.id}/revoke`, { method: "POST" }); return {}; }
  if (modal.kind === "key-rotate") { ctx.generatedKey = (await api.request(base + `/service-keys/${item.id}/rotate`, { method: "POST" })).data.key; return {}; }
  return null;
}

export async function workflowAction(action, id, { api, ctx, openModal, render, navigate, load, toast }) {
  if (!action.startsWith("workflow-")) return false;
  const job = ctx.data.item;
  if (action === "workflow-new") id === "train" ? navigate("/train/new") : openModal("job-new", { kind: id });
  if (action === "workflow-edit") job.kind === "train" ? navigate(`/train/new?edit=${job.id}`) : openModal("job-edit", job);
  if (action === "workflow-stop") openModal("job-stop", job);
  if (action === "workflow-priority") openModal("job-priority", job);
  if (action === "workflow-submit") {
    const model = ctx.data.options?.models.find(item => item.id === job.model_version_id);
    if (job.kind === "service" && !job.config.inference && (job.snapshot?.trainer_id === "qwen-lora-v1" || model?.trainer_id === "qwen-lora-v1")) { openModal("job-edit", job); return true; }
    await api.request(`/workspaces/${ctx.workspace.id}/jobs/${id}/submit`, { method: "POST", revision: job.revision }); await load();
  }
  if (action === "workflow-retry") { const result = (await api.request(`/workspaces/${ctx.workspace.id}/jobs/${id}/retry`, { method: "POST" })).data; navigate(result.kind === "train" ? `/train/new?edit=${result.id}` : `/runs/${result.id}`); }
  if (action === "workflow-clone") { const result = (await api.request(`/workspaces/${ctx.workspace.id}/jobs/${id}/clone`, { method: "POST" })).data; toast("已创建副本草稿"); navigate(result.kind === "train" ? `/train/new?edit=${result.id}` : `/runs/${result.id}`); }
  if (action === "workflow-deploy" || action === "workflow-evaluate") openModal("job-new", { kind: action === "workflow-deploy" ? "service" : "evaluate", model_version_id: id, dataset_version_id: job.dataset_version_id, device_kind: job.device_kind });
  if (action === "workflow-invoke") openModal("service-invoke", job);
  if (action === "workflow-revoke-key") openModal("key-revoke", ctx.data.data.find(item => item.id === id));
  if (action === "workflow-rotate-key") openModal("key-rotate", ctx.data.data.find(item => item.id === id));
  if (action === "workflow-copy-key") { await navigator.clipboard.writeText(ctx.generatedKey); toast("已复制"); }
  if (action === "workflow-hide-key") { ctx.generatedKey = null; render(); }
  return true;
}

export function workflowModelChanged(form, ctx) {
  const selected = ctx.data.options?.models.find(item => item.id === form.elements.model_version_id.value);
  if (form.elements.dataset_version_id) form.elements.dataset_version_id.innerHTML = options((ctx.data.options?.datasets || []).filter(item => item.task_type === selected?.task_type).map(item => [item.id, `${item.name} / v${item.number}`]));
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
