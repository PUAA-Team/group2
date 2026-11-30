import { badge, btn, can, date, dsPageHeader, e, fieldsInfo, jobDuration, progressBar, sectionCard, tableBare, tag, TASKS } from "./components.js?v=stage58-2";
import { autoRefreshControl } from "./auto-refresh.js";
import { reviewButton } from './governance.js?v=stage58-2';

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
  let panel;
  if (tab === "metrics") panel = `<div class="execution-charts ${llm ? "execution-single-chart" : ""}">${metricChart(events, ["loss", "val_loss"], "训练损失")}${llm ? "" : metricChart(events, ["accuracy", "val_accuracy"], "准确率")}</div>` +
    (events.some(event => event.type === "metric") ? sectionCard("指标明细", tableBare(["Epoch", "Loss", "验证 Loss", ...(llm ? [] : ["准确率", "验证准确率"])], events.filter(event => event.type === "metric").map(({ payload: row }) => [row.epoch, ...["loss", "val_loss", ...(llm ? [] : ["accuracy", "val_accuracy"])].map(key => row[key] == null ? "—" : Number(row[key]).toFixed(4))])), "", false) : "");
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
  } else panel = `<div class="console-detail-grid">${sectionCard("执行信息", fieldsInfo([["模型", e(model ? `${model.name} / ${model.version}` : job.model_name || job.model_version_id)], ["数据集", e(dataset ? `${dataset.name} / v${dataset.number}` : job.dataset_name || job.dataset_version_id || "—")], ["任务类型", tag(TASKS[job.task_type || job.snapshot?.task_type] || "待提交")], ["执行设备", tag(job.device_kind === "cuda" ? "GPU" : "CPU")], ["优先级", e(job.priority ?? 0)], ["创建时间", date(job.created_at)], ["结束时间", date(job.execution?.finished_at)], ["已用时长", spent], ["当前进度", progress]]), badge(statusNames[job.status] || job.status))}${sectionCard("训练参数", fieldsInfo(Object.entries(parameterNames).filter(([key]) => config[key] != null && (llm || !["max_length", "lora_rank"].includes(key))).map(([key, label]) => [label, e(config[key])])))}</div>` +
    (job.status === "succeeded" ? sectionCard("执行结果", `<section class="console-summary console-summary-three">${outcomes.map(([label, value]) => `<div><span>${e(label)}</span><strong>${e(value)}</strong></div>`).join("")}</section>` +
      (([["训练样本", result.training_samples], ["验证样本", result.validation_samples], ["响应 Token", result.response_tokens], ["困惑度", result.perplexity]].filter(([, value]) => value != null).length)
        ? fieldsInfo([["训练样本", result.training_samples], ["验证样本", result.validation_samples], ["响应 Token", result.response_tokens], ["困惑度", result.perplexity]].filter(([, value]) => value != null).map(([key, value]) => [key, e(value)])) : "") +
      (result.confusion_matrix && Array.isArray(result.labels) ? `<div class="section-heading"><h2>混淆矩阵</h2>${tag("行：实际 / 列：预测")}</div>${tableBare(["类别", ...result.labels], result.confusion_matrix.map((row, index) => [result.labels[index], ...row]))}` : ""), result.mock ? badge("演示数据") : "") : "");
  // 56-3：详情页头改走 dsPageHeader，副标题为任务类型 · 模型 / 数据版本 · 设备；
  // 概况 tab 的两张卡、执行结果、指标明细、运行日志、模型产物全部改走
  // sectionCard（卡内表格用 tableBare，不再卡片嵌套卡片）；指标图与
  // 日志搜索工具栏结构不变，标签页与状态徽标口径不变。
  const subtitle = [TASKS[job.task_type || job.snapshot?.task_type] || "待提交",
    model ? `${model.name} / ${model.version}` : "", dataset ? `${dataset.name} / v${dataset.number}` : "",
    job.device_kind === "cuda" ? "GPU" : "CPU"].filter(Boolean).join(" · ");
  return `<div class="breadcrumb"><a href="#/runs">训练任务</a><span>/</span><span>${e(job.name)}</span></div>` + dsPageHeader(job.name, subtitle, actions) +
    `<div class="tabs">${tabs.map(([key, label]) => `<a class="tab ${key === tab ? "active" : ""}" href="#/runs/${e(job.id)}?tab=${key}" ${key === tab ? 'aria-current="page"' : ""}>${label}</a>`).join("")}</div>` +
    (job.queue_reason ? `<div class="notice">${e(job.queue_reason)}</div>` : "") +
    (job.status === "failed" && job.failure ? failureSummaryCard(job) : "") +
    (job.error ? `<div class="notice notice-danger" role="alert">${e(job.error)}</div>` : "") + panel;
}
