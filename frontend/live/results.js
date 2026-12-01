import { badge, date, dsMetaGrid, dsPageHeader, e, fieldsInfo, jobDuration, link, options, pager, raw, sectionCard, table, tableBare, tag, TASKS } from "./components.js?v=stage61-1";
import { compareChart, curveCompareTitle, mockCurvePoints, sharedCurveMetrics } from "./training-curves.js?v=stage61-1";

const METRICS = { accuracy: "准确率", macro_f1: "Macro F1", loss: "Loss", validation_loss: "验证 Loss", perplexity: "困惑度", samples: "样本数", training_samples: "训练样本", validation_samples: "验证样本", response_tokens: "响应 Token" };
const PARAMETERS = { epochs: '训练轮次', batch_size: '批量大小', learning_rate: '学习率', validation_ratio: '验证比例', seed: '随机种子', max_length: '最大序列长度', lora_rank: 'LoRA 秩' };
const format = (key, value) => value == null ? "—" : key === "accuracy" ? `${(value * 100).toFixed(2)}%` : Number.isInteger(value) ? e(value) : e(Number(value).toFixed(4));
// 对比表最佳值：准确率 / Macro F1 越高越好，Loss 类越低越好；样本数与 Token 数不参与比较。
const BEST_HIGHER = new Set(["accuracy", "macro_f1"]);
const BEST_LOWER = new Set(["loss", "validation_loss", "perplexity"]);
const bestValues = (key, items) => {
  const values = items.map(item => item.metrics[key]).filter(value => typeof value === "number" && Number.isFinite(value));
  if (items.length < 2 || values.length < 2 || new Set(values).size < 2) return new Set();
  const best = BEST_HIGHER.has(key) ? Math.max(...values) : BEST_LOWER.has(key) ? Math.min(...values) : null;
  return best == null ? new Set() : new Set([best]);
};
const metricCell = (key, value, best) => best.has(value)
  ? raw(`<strong class="live-best" title="本组最佳">${format(key, value)}</strong>`) : format(key, value);
// 混淆矩阵：对角线（预测正确）用深青绿底纹强调；行列头不变。
const confusionMatrix = (labels, matrix) => `<div class="section-heading"><h2>混淆矩阵</h2>${tag("行：实际 / 列：预测")}</div>` +
  table(["类别", ...labels], matrix.map((row, index) => [labels[index], ...row.map((value, column) =>
    index === column ? raw(`<span class="live-matrix-diag">${e(value)}</span>`) : value)]));
const worstF1 = classes => {
  const scored = (classes || []).filter(item => typeof item.f1 === "number" && Number.isFinite(item.f1));
  if (scored.length < 2) return null;
  return scored.reduce((worst, item) => item.f1 < worst.f1 ? item : worst);
};
export const isResultPage = path => path === "/evaluation/compare" || path === "/runs/compare" || /^\/evaluation\/errors\/[^/]+$/.test(path);

export async function loadResults(api, ctx, signal) {
  const base = `/workspaces/${ctx.workspace.id}`;
  if (ctx.path === "/runs/compare") {
    const query = new URLSearchParams();
    for (const id of ctx.params.getAll("job_ids")) query.append("job_ids", id);
    return (await api.request(`${base}/jobs/compare?${query}`, { signal })).data;
  }
  if (ctx.path === "/evaluation/compare") {
    const query = new URLSearchParams();
    for (const id of ctx.params.getAll("ids")) query.append("ids", id);
    return (await api.request(`${base}/evaluation-comparison?${query}`, { signal })).data;
  }
  const id = ctx.path.split("/").at(-1);
  return (await api.request(`${base}/jobs/${encodeURIComponent(id)}/error-samples?page=${ctx.page}&page_size=20`, { signal })).data;
}

export function renderResults(ctx) {
  const data = ctx.data;
  if (ctx.path === "/runs/compare") return renderJobCompare(ctx);
  if (ctx.path !== "/evaluation/compare") {
    const heading = dsPageHeader("错误样本", data.error_sample_count == null ? "" : `共 ${data.error_sample_count} 条错误样本`, link("返回评估", `/runs/${data.job_id}`));
    if (!data.supported) return heading + '<div class="empty-state">此评估未报告样本级结果</div>';
    const samples = data.samples || [];
    // 56-3：错误样本页同样走 dsPageHeader + dsMetaGrid，表格进无框区块。
    return heading + dsMetaGrid([["错误总数", e(data.error_sample_count)], ["已报告", e(data.reported_count)]]) +
      sectionCard("", table(["样本", "实际", "预测", "内容"], samples.map(item => [item.index + 1, raw(tag(item.actual)), raw(tag(item.predicted)),
        data.task_type === "image_classification" ? raw(`<img class="data-thumbnail" src="/api/v1/workspaces/${e(ctx.workspace.id)}/dataset-versions/${e(data.version_id)}/images/${item.index}" alt="样本 ${item.index + 1}"/>`) : raw(`<div class="data-sample-text">${e(item.source?.text || "")}</div>`) ])), "", false) +
      pager({ page: ctx.page, page_size: 20, total: data.reported_count });
  }
  const items = data.items || [], metrics = Object.keys(METRICS).filter(key => items.some(item => key in item.metrics));
  const headers = ["指标", ...items.map(item => item.name)];
  // 56-3：评估对比页同样走 dsPageHeader + dsMetaGrid；对比表、评估配置与
  // 各模型混淆矩阵各自进 sectionCard（对比表自带外框故用无框变体）。
  return `<div class="breadcrumb">${link("模型评估", "/evaluation")} / 结果对比</div>` + dsPageHeader("评估对比", `${TASKS[data.task_type] || ""}${data.dataset ? ` · ${data.dataset.name} / v${data.dataset.number}` : ""}`) +
    dsMetaGrid([["任务", tag(TASKS[data.task_type])], ["数据版本", link(`${data.dataset.name} / v${data.dataset.number}`, `/datasets/${data.dataset.id}`)]]) +
    sectionCard("模型对比", table(headers, [["模型", ...items.map(item => raw(link(`${item.model_name} / ${item.model_version}`, `/models/${item.model_id}`)))],
      ...metrics.map(key => { const best = bestValues(key, items); return [METRICS[key], ...items.map(item => metricCell(key, item.metrics[key], best))]; }),
      ["评估时间", ...items.map(item => date(item.created_at))], ["样本分析", ...items.map(item => item.errors_available ? raw(link("错误样本", `/evaluation/errors/${item.id}`)) : "—")]]), "", false) +
    sectionCard("评估配置", fieldsInfo(Object.entries(data.config || {}).filter(([key, value]) => value != null && (data.task_type === 'llm_sft' || !['max_length', 'lora_rank'].includes(key))).map(([key, value]) => [PARAMETERS[key] || key, e(value)]))) +
    items.filter(item => Array.isArray(item.confusion_matrix) && Array.isArray(item.labels)).map(item =>
      sectionCard("", `<div class="section-heading"><h2>${e(item.name)}</h2></div>` + confusionMatrix(item.labels, item.confusion_matrix), "", false)).join("");
}

// 作业对比（stage 57-1，方向 57 新功能）：两条训练作业并排对比——
// 指标、配置差异与结果摘要。状态文案与 workflows.js 的 JOB_STATUS 同口径，
// 此处单列一份（results.js 被 workflows.js 引用，反向引用会成环）。
const JOB_STATUS = { draft: "草稿", queued: "排队中", preparing: "准备中", running: "运行中", ready: "运行中", stopping: "停止中", stopped: "已停止", cancelled: "已取消", succeeded: "已完成", failed: "失败" };
// 配置值展示：缺失为“—”，对象/数组按 JSON 原样展示（转义后输出），其余按字符串展示。
const configValue = value => value == null ? "—" : typeof value === "object" ? e(JSON.stringify(value)) : e(String(value));
const diffCell = (value, same) => same ? configValue(value) : raw(`<strong>${configValue(value)}</strong>`);

export function renderJobCompare(ctx) {
  const { jobs = [], config_diff = [], metrics = [] } = ctx.data;
  const [a, b] = jobs;
  if (!a || !b) return dsPageHeader("作业对比") + '<div class="empty-state"><h3>请选择两条训练作业进行对比</h3></div>';
  const items = jobs.map((job, index) => ({ name: job.name, metrics: Object.fromEntries(metrics.map(row => [row.key, row[index === 0 ? "a" : "b"]])) }));
  const identity = (label, cellA, cellB) => [label, cellA, cellB];
  const jobCell = job => raw(link(job.name, `/runs/${job.id}`));
  const statusCell = job => raw(badge(JOB_STATUS[job.status] || job.status));
  const mockCell = job => job.is_mock || job.result?.mock ? raw(badge("演示数据")) : "—";
  const datasetCell = job => job.dataset_name ? e(`${job.dataset_name}${job.dataset_number ? ` / v${job.dataset_number}` : ""}`) : "—";
  const modelCell = job => job.model_name ? e(`${job.model_name}${job.model_version ? ` / ${job.model_version}` : ""}`) : "—";
  const summary = job => fieldsInfo([["状态", statusCell(job)], ["用时", e(jobDuration(job))],
    ["样本数", e(job.result?.samples ?? job.result?.training_samples ?? "—")],
    ...(job.error ? [["错误", e(job.error)]] : [])]) +
    (Array.isArray(job.result?.labels) && Array.isArray(job.result?.confusion_matrix)
      ? confusionMatrix(job.result.labels, job.result.confusion_matrix) : "");
  // 57-1：作业信息 / 指标对比 / 配置差异 / 结果摘要四张卡片；
  // 指标最佳值高亮复用评估对比的 bestValues/metricCell 口径（准确率与
  // Macro F1 越高越好、Loss 类越低越好，单值或两值相同时不标注）；
  // 配置差异行：不同的值加粗并在标题行注明，相同行不加粗。
  // 57-2：新增“训练曲线”卡片（57-1 残留）：两条作业的曲线画在
  // 同一张图上叠加对比；后端 curves 取自真实指标事件，mock 作业无事件时
  // 走确定性曲线并标注“演示曲线”，两条都没有曲线时只给空态。
  // 60-3：不再只画 loss/accuracy 两类，改为两条作业共有的全部数值指标
  // 各画一张叠加图（sharedCurveMetrics 口径，指标名走中文标签）。
  const curves = ctx.data.curves || [];
  const jobSeries = jobs.map((job, index) => {
    const real = curves[index] || [];
    if (real.length) return { points: real, demo: false };
    const mock = mockCurvePoints(job);
    return { points: mock, demo: mock.length > 0 };
  });
  // 60-3：训练曲线不再只画 loss/accuracy 两类，改为两条作业指标事件里
  // 共有的全部数值指标各画一张叠加图（同一 compareChart 口径）；只有一
  // 张图时单列展示；两条都没有曲线时只给空态，没有共有指标时另给空态。
  const curvePairs = sharedCurveMetrics(jobSeries[0].points, jobSeries[1].points);
  const curveCharts = curvePairs.map(pair => compareChart(jobSeries[0].points, jobSeries[1].points,
    pair.key, curveCompareTitle(pair.key), a.name, b.name, jobSeries[0].demo, jobSeries[1].demo)).join("");
  const curveEmpty = jobSeries.every(item => !item.points.length)
    ? '<div class="empty-state"><h3>暂无指标曲线</h3></div>'
    : '<div class="empty-state"><h3>暂无共有指标曲线</h3></div>';
  const curveCard = sectionCard("训练曲线",
    curvePairs.length
      ? `<div class="execution-charts ${curvePairs.length <= 1 ? "execution-single-chart" : ""}">${curveCharts}</div>`
      : curveEmpty, "", false);
  return `<div class="breadcrumb">${link("训练任务", "/runs")} / 作业对比</div>` + dsPageHeader("作业对比", `${a.name} 对比 ${b.name}`) +
    sectionCard("作业信息", table(["", a.name, b.name], [
      identity("作业", jobCell(a), jobCell(b)),
      identity("状态", statusCell(a), statusCell(b)),
      identity("模型", modelCell(a), modelCell(b)),
      identity("数据集", datasetCell(a), datasetCell(b)),
      identity("设备", e(a.device_kind === "cuda" ? "GPU" : "CPU"), e(b.device_kind === "cuda" ? "GPU" : "CPU")),
      identity("创建时间", date(a.created_at), date(b.created_at)),
      identity("演示", mockCell(a), mockCell(b))]), "", false) +
    sectionCard("指标对比", table(["指标", a.name, b.name], metrics.map(row => {
      const best = bestValues(row.key, items);
      return [METRICS[row.key] || row.key, metricCell(row.key, row.a, best), metricCell(row.key, row.b, best)];
    }), "暂无可对比指标"), "", false) + curveCard +
    sectionCard("配置差异", table(["参数", a.name, b.name], config_diff.map(row =>
      [PARAMETERS[row.key] || row.key, diffCell(row.a, row.same), diffCell(row.b, row.same)]), "两份配置完全相同"), tag("加粗表示不同"), false) +
    sectionCard("结果摘要", jobs.map(job => `<div class="section-heading"><h2>${e(job.name)}</h2></div>` + summary(job)).join(""), "", false);
}

export function renderCallHistory(ctx) {
  const counts = ctx.data.callStatistics || {}, history = ctx.data.callHistory || { data: [] };
  const states = { pending: "排队中", succeeded: "已完成", failed: "失败" };
  const ms = value => value == null ? "—" : `${value} ms`;
  const empty = ctx.params?.get("call_status") ? "没有符合筛选条件的调用记录" : "暂无调用记录";
  // 56-3：调用记录进 sectionCard（标题行放状态筛选下拉），计数改走 dsMetaGrid，
  // 卡内表格用 tableBare，不再卡片嵌套卡片；空态文案口径不变。
  return sectionCard("调用记录",
    dsMetaGrid([["总调用", e(counts.total ?? 0)], ["成功", e(counts.succeeded ?? 0)], ["失败", e(counts.failed ?? 0)], ["等待中", e(counts.pending ?? 0)],
      ["计时样本", e(counts.measured_calls ?? 0)], ["平均等待与响应", ms(counts.mean_ms)]]) +
    (history.data.length ? tableBare(["请求", "调用人", "状态", "提交时间", "完成时间", "等待与响应"], history.data.map(item => [item.id, item.actor_name, raw(badge(states[item.status])), date(item.created_at), date(item.completed_at), ms(item.elapsed_ms)]))
      : `<div class="empty-state"><h3>${e(empty)}</h3></div>`),
    `<select class="select" data-query-filter="call_status" aria-label="调用状态">${options([["", "全部状态"], ...Object.entries(states)], ctx.params?.get("call_status"))}</select>`) +
    pager(history.pagination);
}

export function renderEvaluationReport(ctx) {
  const report = ctx.data.evaluationSummary;
  if (!report) return '';
  const base = `/api/v1/workspaces/${encodeURIComponent(ctx.workspace.id)}/jobs/${encodeURIComponent(report.job_id)}/evaluation-report`;
  const download = `<div class="heading-actions"><a class="btn btn-secondary" href="${base}?format=json">下载 JSON</a><a class="btn btn-secondary" href="${base}?format=csv">下载 CSV</a></div>`;
  const score = value => value == null ? '—' : `${(value * 100).toFixed(2)}%`;
  const metricEntries = Object.entries(report.metrics || {}).filter(([, value]) => typeof value === "number" && Number.isFinite(value));
  const metricStrip = metricEntries.length ? `<div class="live-stat-strip">${metricEntries.map(([key, value]) =>
    `<div><span>${e(METRICS[key] || key)}</span><strong>${key === "accuracy" || key === "macro_f1" ? score(value) : e(Number.isInteger(value) ? value : Number(value).toFixed(4))}</strong></div>`).join("")}</div>` : "";
  const worst = worstF1(report.per_class);
  const perClass = report.per_class ? (report.per_class.length ? tableBare(['类别', '精确率', '召回率', 'F1', '样本数'], report.per_class.map(item =>
    [raw(tag(item.label)), score(item.precision), score(item.recall),
      worst && item.label === worst.label && item.f1 === worst.f1 ? raw(`<span class="live-worst" title="F1 最低类别">${score(item.f1)}</span>`) : score(item.f1),
      item.support])) : '<div class="empty-state"><h3>暂无分类指标</h3></div>') : '';
  const matrix = Array.isArray(report.labels) && Array.isArray(report.confusion_matrix) ? confusionMatrix(report.labels, report.confusion_matrix) : '';
  // 56-3：评估报告进 sectionCard（标题行放下载入口），总体指标统计条
  // （.live-stat-strip，22-6 口径）与逐类表（卡内用 tableBare）同在一张卡内，
  // 混淆矩阵另起一个无框区块，不再与报告卡嵌套。
  return sectionCard("评估报告", metricStrip + perClass +
    (worst ? `<p>F1 最低类别：${e(worst.label)}（${score(worst.f1)}），可优先补该类样本或检查标注。</p>` : ""), download) +
    (matrix ? sectionCard("", matrix, "", false) : '');
}
