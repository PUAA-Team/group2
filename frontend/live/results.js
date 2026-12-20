import { badge, btn, can, date, e, fieldsInfo, link, options, pageHeader, pager, raw, table, tag, TASKS } from "./components.js?v=stage20a-2";
import { performanceCell } from "./version-comparison.js?v=stage20a-2";
import { comparisonDownloads, evaluationTrend, versionOrder } from "./evaluation-trend.js?v=stage20a-2";
import { serviceMonitor, failureName } from "./service-monitor.js?v=stage20a-2";
import { latencyChart } from "./latency.js?v=stage20a-2";

const METRICS = { accuracy: "准确率", macro_f1: "Macro F1", loss: "Loss", validation_loss: "验证 Loss", perplexity: "困惑度", samples: "样本数", response_tokens: "响应 Token", error_sample_count: "错分样本" };
const format = (key, value) => value == null ? "—" : key === "accuracy" ? `${(value * 100).toFixed(2)}%` : Number.isInteger(value) ? e(value) : e(Number(value).toFixed(4));
function metricKeys(task) {
  return task === "llm_sft"
    ? ["loss", "validation_loss", "perplexity", "response_tokens", "samples"]
    : ["accuracy", "macro_f1", "loss", "validation_loss", "samples", "error_sample_count"];
}

export function evaluationMetrics(result, task) {
  return metricKeys(task).filter(key => result[key] != null).map(key => [METRICS[key], format(key, result[key])]);
}

export function selectedEvaluations(ctx) {
  const selection = ctx.evaluationSelection;
  return selection && ctx.path === "/evaluation" && selection.workspaceId === ctx.workspace?.id &&
    selection.userId === ctx.session?.user?.id ? selection.items : [];
}

export function selectEvaluation(ctx, id, checked) {
  const items = selectedEvaluations(ctx).filter(item => item.id !== id);
  if (checked) {
    const job = ctx.data.data.find(item => item.id === id);
    if (job?.status !== "succeeded") return "只能选择已完成的评估";
    if (items.length >= 6) return "最多选择 6 项评估";
    if (items.length && (items[0].dataset_version_id !== job.dataset_version_id || items[0].task_type !== job.task_type)) {
      return "请选择相同数据版本和任务类型的评估";
    }
    const config = job.config ? JSON.stringify(Object.entries(job.config).sort(([a], [b]) => a.localeCompare(b))) : null;
    if (config && items.some(item => item.config && item.config !== config)) return "请选择评估配置相同的任务";
    items.push({ id, name: job.name, model_version_id: job.model_version_id, config,
      dataset_version_id: job.dataset_version_id, task_type: job.task_type });
  }
  ctx.evaluationSelection = { workspaceId: ctx.workspace.id, userId: ctx.session?.user?.id, items };
  return "";
}

export const isResultPage = path => path === "/evaluation/compare" || /^\/evaluation\/errors\/[^/]+$/.test(path);

export async function loadResults(api, ctx, signal) {
  const base = `/workspaces/${ctx.workspace.id}`;
  if (ctx.path === "/evaluation/compare") {
    const query = new URLSearchParams();
    for (const id of ctx.params.getAll("ids")) query.append("ids", id);
    return (await api.request(`${base}/evaluation-comparison?${query}`, { signal })).data;
  }
  const id = ctx.path.split("/").at(-1);
  const query = new URLSearchParams({ page: ctx.page, page_size: 20 });
  for (const key of ["actual", "predicted"]) if (ctx.params.get(key)) query.set(key, ctx.params.get(key));
  return (await api.request(`${base}/jobs/${encodeURIComponent(id)}/error-samples?${query}`, { signal })).data;
}

function errorBreakdown(ctx) {
  const { pair_counts: pairs = [], reported_count: reported, filtered_count: filtered, truncated } = ctx.data;
  const partial = !pairs.length || pairs.some(pair => pair.total == null);
  const count = pair => pair.total ?? pair.reported;
  const actual = ctx.params?.get("actual"), predicted = ctx.params?.get("predicted");
  const filter = (key, label) => {
    const totals = new Map();
    for (const pair of pairs) totals.set(pair[key], (totals.get(pair[key]) || 0) + count(pair));
    const choices = [...totals].map(([value, size]) => [value, `${value}（${size}）`]);
    return `<label>${label}<select class="select filter-select" data-query-filter="${key}">${options([["", "全部"], ...choices], ctx.params?.get(key))}</select></label>`;
  };
  const breakdown = pairs.map(pair => {
    const query = new URLSearchParams({ actual: pair.actual, predicted: pair.predicted });
    const active = pair.actual === actual && pair.predicted === predicted;
    return `<a class="error-pair" href="#${e(ctx.path)}?${e(query)}" ${active ? 'aria-current="true"' : ""}>` +
      `<span>${e(pair.actual)} → ${e(pair.predicted)}</span><b>${e(count(pair))} 条</b></a>`;
  }).join("");
  return fieldsInfo([["错分总数", e(ctx.data.error_sample_count)], ["可查明细", e(reported)]]) +
    (truncated ? `<div class="notice">仅保留 ${e(reported)} 条错分明细。${partial ? "缺少完整统计，分布按已保留明细计算。" : "分布按全部错分统计，筛选仅显示已保留的明细。"}</div>` : "") +
    (pairs.length ? `<div class="section-heading"><h2>错分分布</h2>${tag("实际 → 预测")}</div><div class="error-pairs">${breakdown}</div>` : "") +
    `<div class="toolbar error-filters"><div class="heading-actions">${filter("actual", "实际类别")}${filter("predicted", "预测类别")}${actual || predicted ? link("清除筛选", ctx.path) : ""}</div><span>匹配 ${e(filtered ?? reported)} 条明细</span></div>`;
}

export function renderResults(ctx) {
  const data = ctx.data;
  if (ctx.path !== "/evaluation/compare") {
    const heading = pageHeader("错误样本", "", link("返回评估", `/runs/${data.job_id}`));
    if (!data.supported) return heading + '<div class="empty-state">此评估未报告样本级结果</div>';
    const samples = data.samples || [];
    return heading + errorBreakdown(ctx) +
      '<div class="error-details">' + table(["样本", "实际", "预测", "内容"], samples.map(item => [item.index + 1, raw(tag(item.actual)), raw(tag(item.predicted)),
        data.task_type === "image_classification" ? raw(`<img class="data-thumbnail" src="/api/v1/workspaces/${e(ctx.workspace.id)}/dataset-versions/${e(data.version_id)}/images/${item.index}" alt="样本 ${item.index + 1}"/>`) : raw(`<div class="data-sample-text">${e(item.source?.text || "")}</div>`) ]), "无匹配的错分明细") + "</div>" +
      pager({ page: ctx.page, page_size: 20, total: data.filtered_count ?? data.reported_count });
  }
  const items = versionOrder(data.items || []), metrics = metricKeys(data.task_type).filter(key => items.some(item => item.metrics[key] != null));
  const baseline = items.find(item => item.id === ctx.params?.get("baseline")) || data.items?.[0];
  const headers = ["指标", ...items.map(item => (item === baseline ? "基准 · " : "") + (item.name || item.id))];
  const choices = items.map(item => [item.id, `${item.model_version || ""} · ${item.name || item.id}`]);
  return `<div class="breadcrumb">${link("模型评估", "/evaluation")} / 结果对比</div>` + pageHeader("评估对比", "", comparisonDownloads(ctx, data.items || [], baseline)) +
    fieldsInfo([["任务", tag(TASKS[data.task_type])], ["数据版本", link(`${data.dataset.name} / v${data.dataset.number}`, `/datasets/${data.dataset.id}`)]]) +
    `<div class="toolbar baseline-picker"><label>对比基准<select class="select filter-select" data-query-filter="baseline">${options(choices, baseline?.id)}</select></label>` +
    `<span>${data.task_type === "llm_sft" ? "损失和困惑度越低越好" : "准确率变化按百分点显示"}</span></div>` +
    evaluationTrend(items, baseline, metrics, METRICS, format, ctx.params?.get("trend_metric")) +
    `<div class="metric-comparison${items.length === 2 ? " compare-two" : ""}">` +
    table(headers, [["模型", ...items.map(item => raw(link(`${item.model_name} / ${item.model_version}`, `/models/${item.model_id}`)))],
      ["评估时间", ...items.map(item => raw(link(date(item.created_at), `/runs/${item.id}`)))],
      ...metrics.map(key => [METRICS[key], ...items.map(item => {
        const value = item.metrics[key], formatted = format(key, value);
        return item === baseline ? formatted : performanceCell(key, value, baseline.metrics[key], formatted);
      })]),
      ...(can(ctx, "datasets.read") && items.some(item => item.errors_available)
        ? [["样本分析", ...items.map(item => item.errors_available ? raw(link("错误样本", `/evaluation/errors/${item.id}`)) : "—")]] : [])]) + "</div>" +
    (data.task_type === "llm_sft" && data.config?.max_length != null
      ? fieldsInfo([["最大序列长度", e(data.config.max_length)]]) : "") +
    items.filter(item => Array.isArray(item.confusion_matrix) && Array.isArray(item.labels)).map(item =>
      `<div class="section-heading"><h2>${e(item.name)}</h2>${tag("行：实际 / 列：预测")}</div>` +
      `<div class="evaluation-matrix">${table(["类别", ...item.labels], item.confusion_matrix.map((row, index) => [item.labels[index], ...row]))}</div>`).join("");
}

export function renderPrediction(call) {
  if (!call) return "";
  if (call.status === "pending") return '<div role="status" class="notice">等待推理</div>';
  const prediction = call.result || {};
  if (call.status === "failed" || prediction.error) {
    return `<div class="notice notice-danger" role="alert">${e(prediction.error || "推理失败")}</div>`;
  }
  if (prediction.label) {
    const score = prediction.scores?.[prediction.label];
    const fields = [["分类结果", tag(prediction.label)]];
    if (Number.isFinite(score)) fields.push(["预测概率", `${(score * 100).toFixed(2)}%`]);
    return fieldsInfo(fields);
  }
  return `<pre class="execution-output">${e(prediction.text ?? JSON.stringify(prediction, null, 2))}</pre>`;
}

export function renderCallHistory(ctx) {
  const counts = ctx.data.callStatistics || {}, history = ctx.data.callHistory || { data: [] };
  const states = { pending: "排队中", succeeded: "已完成", failed: "失败" };
  const ms = value => value == null ? "—" : `${value} ms`;
  return serviceMonitor(counts, ctx.data.item) + `<div class="section-heading"><h2>调用统计</h2></div>` +
    fieldsInfo([["总调用", e(counts.total ?? 0)], ["成功", e(counts.succeeded ?? 0)], ["失败", e(counts.failed ?? 0)], ["等待中", e(counts.pending ?? 0)],
      ["计时样本", e(counts.measured_calls ?? 0)], ["平均耗时", ms(counts.mean_ms)],
      ["最短耗时", ms(counts.min_ms)], ["最长耗时", ms(counts.max_ms)]]) +
    latencyChart(counts.latency_samples || [], ctx.params?.get("trend_size")) +
    `<div class="section-heading"><h2>调用记录</h2><select class="select filter-select" data-query-filter="call_status" aria-label="调用状态">${options([["", "全部状态"], ...Object.entries(states)], ctx.params?.get("call_status"))}</select></div>` +
    `<div class="call-history">${table(["状态", "调用人", "异常分类", "操作", "提交时间", "完成时间", "等待与响应", "请求 ID"], history.data.map(item => [
      raw(badge(states[item.status])), item.actor_name, item.status === "failed" ? failureName(item.failure_reason) : "—",
      item.is_mine && can(ctx, "services.invoke") && item.status !== "pending"
        ? raw(btn(item.status === "failed" ? "失败原因" : "查看结果", "workflow-call-result", item.id)) : "—",
      date(item.created_at), date(item.completed_at), ms(item.elapsed_ms), item.id
    ]))}</div>` + pager(history.pagination);
}

export function renderEvaluationReport(ctx) {
  const report = ctx.data.evaluationSummary;
  if (!report) return '';
  const base = `/api/v1/workspaces/${encodeURIComponent(ctx.workspace.id)}/jobs/${encodeURIComponent(report.job_id)}/evaluation-report`;
  const download = `<div class="heading-actions"><a class="btn btn-secondary" href="${base}?format=json">下载 JSON</a><a class="btn btn-secondary" href="${base}?format=csv">下载 CSV</a></div>`;
  const score = value => value == null ? '—' : `${(value * 100).toFixed(2)}%`;
  const heading = `<div class="section-heading"><h2>评估报告</h2>${download}</div>`;
  if (!report.per_class) return heading;
  const rows = report.per_class.map((item, index) => {
    const correct = item.correct ?? report.confusion_matrix?.[index]?.[index];
    return [raw(tag(item.label)), score(item.precision), score(item.recall), score(item.f1),
      item.support, correct ?? "—", item.incorrect ?? (correct == null ? "—" : item.support - correct)];
  });
  return heading + `<div class="evaluation-classes">${table(["类别", "精确率", "召回率", "F1", "样本数", "正确", "错分"], rows)}</div>`;
}
