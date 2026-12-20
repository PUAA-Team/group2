import { can, card, e, fieldsInfo, tag } from "./components.js?v=stage22a-sample-scroll-2";

const stages = new Map([
  ["input_transfer", ["输入传输", "检查数据版本是否可下载，再核对节点网络和可用磁盘空间。"]],
  ["preparing", ["环境准备", "核对节点状态、设备授权及运行环境是否支持所选训练器。"]],
  ["model_loading", ["模型加载", "核对权重版本、模型格式和设备可用内存。此阶段尚未进入训练。"]],
  ["training", ["训练", "核对失败前的样本、训练参数与最后一条有效指标。"]],
  ["artifact_upload", ["产物上传", "先核对空间存储额度、产物大小和节点网络，确认产物是否已入库。"]],
]);

// 只信任任务的结构化回报。日志、搜索词、URL 和模型输出都不能提供参数值。
export function suggestedBatch(job) {
  if (job?.kind !== "train" || job.mock || job.status !== "failed" || job.result?.failure_stage !== "training"
      || job.result.failure_code !== "OUT_OF_MEMORY") return null;
  const batch = job.config?.batch_size;
  return Number.isInteger(batch) && batch > 1 && batch <= 64 ? Math.floor(batch / 2) : null;
}

export function repairBatch(ctx, job) {
  if (!job || !can(ctx, "assistants.use") || !can(ctx, "training.write")) return null;
  const choices = ctx.data.options;
  if (!choices?.models?.some(model => model.id === job.model_version_id)
      || !choices?.datasets?.some(dataset => dataset.id === job.dataset_version_id)) return null;
  return suggestedBatch(job);
}

export function explainFailure(job) {
  if (job.mock) return { label: "模拟调度", code: job.result?.failure_code ?? null,
    advice: "该任务未执行真实训练。请检查模拟节点状态、卡数和调度日志。", batch: null };
  const { failure_stage: stage, failure_code: code } = job.result || {};
  const [label, check] = stages.get(stage) || ["阶段未知", "证据不足，请核对任务错误和最后几条日志。"];
  const batch = suggestedBatch(job);
  let advice = check;
  if (stage === "training" && code === "OUT_OF_MEMORY") {
    const memory = job.device_kind === "cuda" ? "显存" : "内存";
    advice = "训练时" + memory + "不足。请先检查设备占用。";
    if (job.config?.batch_size === 1) advice += "批量已为 1，可考虑换用容量更大的设备。";
    else if (batch) advice += "可尝试减小批量，降低峰值占用。";
  }
  return { label, code, advice, batch };
}

export function diagnosisPanel(ctx, job) {
  if (job.kind !== "train" || job.status !== "failed" || !can(ctx, "assistants.use")) return "";
  const { label, code, advice } = explainFailure(job);
  const batch = repairBatch(ctx, job);
  const action = batch ? '<a class="btn btn-secondary" href="#/train/new?copy=' + e(encodeURIComponent(job.id)) +
    '&amp;repair=oom">预览配置副本</a>' : "";
  const details = [["失败阶段", e(label)], ["错误码", '<span class="live-break">' + e(typeof code === "string" ? code : "未上报") + "</span>"], ["建议", e(advice)]];
  if (batch) details.push(["Batch size", e(job.config.batch_size + " → " + batch)]);
  return card('<div class="card-header"><h2>本地诊断</h2><div class="heading-actions">' +
    tag("本地规则") + action + "</div></div>" + fieldsInfo(details));
}
