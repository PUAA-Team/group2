// 只沿用同一执行、同一空间已读取的快照。轮询中的失败不改变原有游标。
export async function readEvents(api, base, item, previous, signal) {
  const execution = item.execution;
  const match = item.kind === "train" && execution?.id && previous?.item?.id === item.id &&
    item.workspace_id && item.workspace_id === previous.item.workspace_id &&
    execution.id === previous.item.execution?.id && execution.event_seq >= previous.item.execution.event_seq;
  const events = match ? previous.events.slice() : [];
  let after = events.at(-1)?.seq || 0;
  const end = execution?.event_seq;
  while (!Number.isInteger(end) || after < end) {
    const batch = (await api.request(`${base}/jobs/${encodeURIComponent(item.id)}/events?after=${after}`, { signal })).data;
    if (!batch.length) break;
    const next = batch.at(-1).seq;
    if (!Number.isInteger(next) || next <= after) throw new Error("事件序号异常，请刷新");
    events.push(...batch);
    after = next;
    if (batch.length < 200) break;
  }
  return events;
}

export function comparisonIds(params) {
  const ids = [...new Set(params.getAll("compare"))];
  if (ids.length < 2 || ids.length > 6 || ids.some(id => !/^job_[a-zA-Z0-9_-]+$/.test(id))) {
    throw new Error("请选择 2 至 6 个训练任务");
  }
  return ids;
}

export function comparable(items) {
  const signature = item => [item.task_type || item.snapshot?.task_type, item.dataset_version_id,
    item.config?.validation_ratio, item.config?.seed, item.task_type === "llm_sft" ? item.config?.max_length : 0];
  const first = signature(items[0]);
  return first.every(value => value != null) && items.every(item => item.kind === "train" &&
    signature(item).every((v,i) => v === first[i]));
}

export async function loadComparison(api, ctx, base, signal) {
  const ids = comparisonIds(ctx.params);
  const items = await Promise.all(ids.map(async id =>
    (await api.request(`${base}/jobs/${id}`, { signal })).data));
  if (!comparable(items)) throw new Error("请选择同一任务类型、数据版本、验证比例、随机种子和序列长度的训练");
  const comparison = await Promise.all(items.map(async item => {
    const previous = ctx.data?.comparison?.find(entry => entry.item.id === item.id);
    return { item, events: await readEvents(api, base, item, previous, signal) };
  }));
  return { comparison };
}

export function metricRows({ item, events }) {
  const result = item.result || {};
  return events.filter(event => event.type === "metric" && Number.isInteger(event.payload?.epoch) && event.payload.epoch > 0)
    .map(event => {
      const row = Object.fromEntries(Object.entries(event.payload).filter(([,value])=>Number.isFinite(value)));
      if (result.validation_samples === 0 || row.validation_samples === 0) {
        delete row.val_loss;
        delete row.val_accuracy;
        delete row.val_perplexity;
        delete row.val_response_tokens;
      }
      if (item.task_type === "llm_sft" || item.snapshot?.task_type === "llm_sft") {
        delete row.val_accuracy;
        delete row.accuracy;
      }
      return row;
    });
}

export function mockMetricsNotice(job, rows) {
  return job.mock === true && job.status === "succeeded" && rows.length === 0
    ? "模拟训练已完成，不生成真实训练指标" : "";
}

export function finalMetrics(result) {
  if (!result || result.validation_samples !== 0) return result || {};
  const clean = { ...result };
  for (const key of ["accuracy","macro_f1","validation_loss","perplexity","confusion_matrix","loss"]) delete clean[key];
  return clean;
}
