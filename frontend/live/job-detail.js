import { badge, btn, can, date, dsJobHero, dsPageHeader, e, fieldsInfo, jobDuration, progressBar, sectionCard, stallBanner, tableBare, tag, TASKS } from "./components.js?v=stage61-4";
import { autoRefreshControl } from "./auto-refresh.js";
import { reviewButton } from './governance.js?v=stage61-4';
import { curveMetricLabel, curveMetricPairs, mockCurveEvents } from "./training-curves.js?v=stage61-4";

const statusNames = { draft: "草稿", queued: "排队中", preparing: "准备中", running: "运行中", stopping: "停止中", stopped: "已停止", cancelled: "已取消", succeeded: "已完成", failed: "失败" };
const parameterNames = { epochs: "Epochs", batch_size: "Batch size", learning_rate: "Learning rate", validation_ratio: "验证比例", seed: "Seed", max_length: "最大长度", lora_rank: "LoRA rank" };
const tabs = [["overview", "概况"], ["metrics", "指标"], ["logs", "日志"], ["outputs", "产物"]];

export function failureSummaryCard(job) {
  const failure = job.failure;
  if (!failure) return "";
  // 失败作业的 result 不带 mock 标记，徽标判定走后端 job_view 补的 is_mock
  //（执行节点名 mock- 前缀或设备型号 mock 前缀），与成功作业结果区的
  // “演示数据”徽标同一文案与 tone。
  // 56-3：失败原因卡片改走 sectionCard（标题行放“演示数据”徽标与错误标签，
  // 与成功作业结果区的徽标同一文案与 tone）；字段与转义口径不变。
  return sectionCard("失败原因",
    fieldsInfo([["错误类型", e(failure.error_label)], ["失败时间", date(failure.failed_at)],
      ["该类型首次出现", date(failure.first_seen_at)],
      ["最近错误", failure.latest_error ? `<span class="live-break">${e(failure.latest_error)}</span>` : "—"]]),
    `${job.is_mock ? badge("演示数据") : ""}${tag(failure.error_label)}`);
}

export function renderTrainingDetail(ctx, metricChart) {
  const job = ctx.data.item, result = job.result || {}, config = job.config || {}, events = ctx.data.events || [];
  const tab = ctx.params?.get("tab") || "overview", write = can(ctx, "training.write");
  const final = ["succeeded", "failed", "stopped", "cancelled"].includes(job.status), llm = job.snapshot?.task_type === "llm_sft" || job.task_type === "llm_sft";
  const model = ctx.data.options?.models.find(item => item.id === job.model_version_id);
  const dataset = ctx.data.options?.datasets.find(item => item.id === job.dataset_version_id);
  const actions = (write ? `<a class="btn btn-secondary" href="#/train/new?copy=${e(job.id)}">复制配置</a>` : "") +
    (write ? btn("克隆", "workflow-clone", job.id) : "") +
    (write && job.status === "draft" ? btn("编辑草稿", "workflow-edit", job.id) + btn("提交", "workflow-submit", job.id, "primary") : "") +
    (job.status === "queued" && can(ctx, "resources.manage") ? btn("调整优先级", "workflow-priority", job.id) : "") +
    (write && !final && job.status !== "draft" ? btn(job.status === "queued" ? "取消任务" : "停止", "workflow-stop", job.id, "secondary", job.status === "stopping") : "") +
    (write && final ? btn("重跑", "workflow-retry", job.id) : "") + reviewButton(ctx, job) + autoRefreshControl(ctx);
  const outcomes = [["准确率", result.accuracy == null ? "—" : `${(result.accuracy * 100).toFixed(1)}%`], ["Macro F1", result.macro_f1 == null ? "—" : result.macro_f1.toFixed(3)], ["Loss", result.validation_loss == null && result.loss == null ? "—" : Number(result.validation_loss ?? result.loss).toFixed(4)]];
  // 已用时长与当前进度：执行起止来自 job.execution（详情接口带出），进度取最新指标事件的 epoch / 配置 epochs。
  const execution = job.execution || {};
  const spent = jobDuration({ ...job, started_at: execution.started_at, finished_at: execution.finished_at });
  const metricRows = events.filter(event => event.type === "metric").map(event => event.payload);
  const latestEpoch = metricRows.length ? Math.max(...metricRows.map(row => Number(row.epoch) || 0)) : null;
  const totalEpochs = Number(config.epochs);
  const progress = latestEpoch != null && Number.isFinite(totalEpochs) && totalEpochs > 0
    ? `${progressBar(Math.min(100, Math.round(latestEpoch / totalEpochs * 100)))}第 ${latestEpoch} / ${totalEpochs} 轮` : "—";
  // 57-2：mock 作业无指标事件时走确定性曲线（与 worker mock_curve 同形状，
  // 仅已完成的 mock 作业；真实作业无事件时仍显示“暂无指标”，不编造）。
  const demoCurve = !metricRows.length && mockCurveEvents(job).length > 0;
  const chartEvents = demoCurve ? mockCurveEvents(job) : events;
  const curveNote = demoCurve ? "演示曲线" : "";
  // 57-2：概况 tab 也给训练曲线（不用切到指标页就能看到走势）；
  // 60-3：不再只画 loss/accuracy 两类，改为该作业指标事件里全部数值
  // 指标各画一张图（与对比页同一配对口径；loss 沿用“训练损失”标题，
  // 其余指标名走中文标签）；有指标时才渲染，无数据时不占位。
  const chartMetricRows = chartEvents.filter(event => event.type === "metric").map(event => event.payload);
  const curvePairs = curveMetricPairs(chartMetricRows);
  const curveSection = curvePairs.length
    ? `<section class="ds-job-section"><div class="ds-dash-section-head"><h2>训练曲线</h2></div><div class="execution-charts ${curvePairs.length <= 1 ? "execution-single-chart" : ""}">${curvePairs.map(pair => metricChart(chartEvents, [pair.key, pair.valKey].filter(Boolean), pair.key === "loss" ? "训练损失" : curveMetricLabel(pair.key), curveNote)).join("")}</div></section>`
    : "";
  let panel;
  // 61-1：指标 tab 与概况 tab 同口径——该作业指标事件里全部数值指标
  // 各画一张图（复用 curvePairs；loss 沿用“训练损失”标题，其余走中文
  // 标签），无指标时仍保留一张“训练损失”空图（“暂无指标”）；指标明细
  // 表同样按配对展开全部指标列（mock 作业无真实事件时不配明细表）。
  const metricKeys = curvePairs.flatMap(pair => [pair.key, ...(pair.valKey ? [pair.valKey] : [])]);
  const metricTitles = curvePairs.flatMap(pair => [curveMetricLabel(pair.key), ...(pair.valKey ? [curveMetricLabel(pair.valKey)] : [])]);
  if (tab === "metrics") panel = `<div class="execution-charts ${curvePairs.length <= 1 ? "execution-single-chart" : ""}">${curvePairs.length ? curvePairs.map(pair => metricChart(chartEvents, [pair.key, pair.valKey].filter(Boolean), pair.key === "loss" ? "训练损失" : curveMetricLabel(pair.key), curveNote)).join("") : metricChart(chartEvents, ["loss", "val_loss"], "训练损失", curveNote)}</div>` +
    (events.some(event => event.type === "metric") ? sectionCard("指标明细", tableBare(["Epoch", ...metricTitles], events.filter(event => event.type === "metric").map(({ payload: row }) => [row.epoch, ...metricKeys.map(key => row[key] == null || !Number.isFinite(row[key]) ? "—" : Number(row[key]).toFixed(4))])), "", false) : "");
  else if (tab === "logs") {
    const search = ctx.params?.get("log_q") || "";
    const allLogs = events.filter(event => event.type === "log").map(event => event.payload.message || "");
    const logs = allLogs.filter(message => !search || message.toLowerCase().includes(search.toLowerCase()));
    panel = `<div class="toolbar"><form class="toolbar-left" data-form="logs-search"><input class="input" type="search" name="log_q" aria-label="搜索日志" placeholder="搜索日志" value="${e(search)}"/><button class="btn btn-secondary" type="submit">搜索</button></form><div class="heading-actions"><a class="btn btn-secondary" href="/api/v1/workspaces/${e(ctx.workspace.id)}/jobs/${e(job.id)}/logs">下载完整日志</a>${can(ctx, "assistants.use") ? btn("智能解释", "assistant-logs-new", job.id) : ""}${btn("刷新", "refresh")}</div></div>` +
      sectionCard("运行日志", `<div class="execution-log-meta" role="status">共 ${allLogs.length} 行${search ? ` · 匹配 ${logs.length} 行` : ""}</div><pre class="execution-log console-log">${e(logs.join("\n") || "暂无匹配日志")}</pre>`, "", false);
  } else if (tab === "outputs") {
    const controls = (job.status === "succeeded" && job.artifact_sha256 ? `<a class="btn btn-secondary" href="/api/v1/workspaces/${e(ctx.workspace.id)}/jobs/${e(job.id)}/artifact">下载产物</a>` : "") +
      (job.output_model_version_id && write ? btn("创建评估", "workflow-evaluate", job.output_model_version_id) : "") +
      (job.output_model_version_id && can(ctx, "services.write") ? btn("部署服务", "workflow-deploy", job.output_model_version_id, "primary") : "");
    panel = job.status === "succeeded" ? sectionCard("模型产物", fieldsInfo([["模型版本", e(job.output_model_version_id || "—")], ["文件大小", job.artifact_bytes == null ? "—" : `${(job.artifact_bytes / 1024).toFixed(1)} KiB`], ["SHA256", `<span class="live-break">${e(job.artifact_sha256 || "—")}</span>`]]), controls) : '<div class="empty-state"><h3>暂无模型产物</h3></div>';
  // 58-3：概况 tab 由双栏卡片网格改为单列纵向分区——执行信息改走
  // 定义列表（标签/值分行、行间分隔线），训练参数改走两列无框表
  // （参数/取值），与 56-3 的双栏 sectionCard 版式区分开；执行结果
  // 仍走 sectionCard + 数字统计条，混淆矩阵仍在执行结果卡内。
  } else panel = `<section class="ds-job-section"><div class="ds-dash-section-head"><h2>执行信息</h2></div><dl class="ds-def-list">${[["模型", e(model ? `${model.name} / ${model.version}` : job.model_name || job.model_version_id)], ["数据集", e(dataset ? `${dataset.name} / v${dataset.number}` : job.dataset_name || job.dataset_version_id || "—")], ["任务类型", tag(TASKS[job.task_type || job.snapshot?.task_type] || "待提交")], ["执行设备", tag(job.device_kind === "cuda" ? "GPU" : "CPU")], ["优先级", e(job.priority ?? 0)], ["创建时间", date(job.created_at)], ["结束时间", date(job.execution?.finished_at)], ["已用时长", spent], ["当前进度", progress]].map(([label, value]) => `<div><dt>${e(label)}</dt><dd>${value}</dd></div>`).join("")}</dl></section>` +
    `<section class="ds-job-section"><div class="ds-dash-section-head"><h2>训练参数</h2></div>${tableBare(["参数", "取值"], Object.entries(parameterNames).filter(([key]) => config[key] != null && (llm || !["max_length", "lora_rank"].includes(key))).map(([key, label]) => [label, e(config[key])]))}</section>` +
    (job.status === "succeeded" ? sectionCard("执行结果", `<section class="console-summary console-summary-three">${outcomes.map(([label, value]) => `<div><span>${e(label)}</span><strong>${e(value)}</strong></div>`).join("")}</section>` +
      (([["训练样本", result.training_samples], ["验证样本", result.validation_samples], ["响应 Token", result.response_tokens], ["困惑度", result.perplexity]].filter(([, value]) => value != null).length)
        ? fieldsInfo([["训练样本", result.training_samples], ["验证样本", result.validation_samples], ["响应 Token", result.response_tokens], ["困惑度", result.perplexity]].filter(([, value]) => value != null).map(([key, value]) => [key, e(value)])) : "") +
      (result.confusion_matrix && Array.isArray(result.labels) ? `<div class="section-heading"><h2>混淆矩阵</h2>${tag("行：实际 / 列：预测")}</div>${tableBare(["类别", ...result.labels], result.confusion_matrix.map((row, index) => [result.labels[index], ...row]))}` : ""), result.mock ? badge("演示数据") : "") : "") + curveSection;
  // 58-3：详情页头副标题并入 hero 事实行（与评估/服务详情同一口径），
  // hero 在标签页下方：左侧状态徽标 + 事实行，右侧已完成时给准确率/
  // F1/Loss 三个大数字，运行中时给已用时长；概况 tab 的执行信息仍保留
  // 完整字段（结束时间/当前进度等），与 hero 不重复。
  const heroFacts = [TASKS[job.task_type || job.snapshot?.task_type] || "待提交",
    model ? `${model.name} / ${model.version}` : "", dataset ? `${dataset.name} / v${dataset.number}` : "",
    job.device_kind === "cuda" ? "GPU" : "CPU"].filter(Boolean).join(" · ");
  const heroNumbers = job.status === "succeeded" ? outcomes.filter(([, value]) => value !== "—")
    : ["running", "preparing", "stopping"].includes(job.status) ? [["已用时长", spent.replace(/^进行中 /, "")]] : [];
  const hero = dsJobHero(badge(statusNames[job.status] || job.status), e(heroFacts), heroNumbers);
  return `<div class="breadcrumb"><a href="#/runs">训练任务</a><span>/</span><span>${e(job.name)}</span></div>` + dsPageHeader(job.name, "", actions) +
    `<div class="tabs">${tabs.map(([key, label]) => `<a class="tab ${key === tab ? "active" : ""}" href="#/runs/${e(job.id)}?tab=${key}" ${key === tab ? 'aria-current="page"' : ""}>${label}</a>`).join("")}</div>` + hero +
    (job.queue_reason ? `<div class="notice">${e(job.queue_reason)}</div>` : "") + stallBanner(job) +
    (job.status === "failed" && job.failure ? failureSummaryCard(job) : "") +
    (job.error ? `<div class="notice notice-danger" role="alert">${e(job.error)}</div>` : "") + panel;
}
