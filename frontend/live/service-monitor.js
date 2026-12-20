import { date, e } from "./components.js?v=stage20a-2";

const causes = {
  timeout: ["请求超时", "查看队列积压和推理耗时，确认 Worker 正在处理请求。"],
  lease_expired: ["执行租约超时", "检查 Worker 与控制端的连接，确认节点已恢复。"],
  service_ended: ["服务已结束", "查看停止记录及空闲停止配置，确认服务状态。"],
  invalid_label: ["输出标签不匹配", "核对部署标签及 Worker 版本。"],
  execution: ["推理执行失败", "由调用者查看失败详情，核对输入格式与模型运行日志。"]
};
export function failureName(reason) {
  return causes[reason]?.[0] || causes.execution[0];
}

export function serviceMonitor(counts, job) {
  const monitor = counts.monitor;
  if (!monitor) return "";
  const pending = counts.pending || 0, limit = monitor.queue_limit;
  const rate = monitor.success_rate == null ? "—" : (monitor.success_rate * 100).toFixed(1) + "%";
  const failures = Object.entries(monitor.failure_counts).sort((a, b) => b[1] - a[1]);
  const total = failures.reduce((sum, [, n]) => sum + n, 0);
  const alert = job?.status !== "ready" ? "" : monitor.lease_expired ? "Worker 租约已过期，请检查节点连接" :
    pending >= limit ? "队列已满，请稍后提交" :
    monitor.oldest_pending_seconds >= monitor.timeout_seconds * .8 ? "有请求接近超时，请检查队列和执行日志" : "";
  const waiting = pending && monitor.oldest_pending_seconds != null ?
    `最早请求已等待 ${e(monitor.oldest_pending_seconds)} 秒` : "当前无等待请求";
  const rows = failures.map(([code, count]) => {
    const [title, advice] = causes[code] || causes.execution;
    return `<li><b>${title} · ${e(count)} 次</b><span>${advice}</span></li>`;
  }).join("");
  return `<section class="service-monitor"><div class="section-heading"><h2>服务监控</h2>
    <span>更新于 ${e(date(monitor.as_of))}</span></div>
    ${alert ? `<div class="notice notice-danger" role="alert">${alert}</div>` : ""}
    <div class="monitor-stats"><div>当前队列<strong>${e(pending)} / ${e(limit)}</strong><small>${waiting}</small></div>
    <div>请求超时<strong>${e(monitor.timeout_seconds)} 秒</strong><small>包含排队时间</small></div>
    <div>近 ${e(monitor.window_minutes)} 分钟成功率<strong>${rate}</strong><small>已完成 ${e(monitor.completed)} 次</small></div>
    <div>近 ${e(monitor.window_minutes)} 分钟失败<strong>${e(total)} 次</strong><small>${failures.length ? failures.length + " 类原因" : "暂无失败记录"}</small></div></div>
    ${rows ? `<ul class="monitor-causes">${rows}</ul>` : ""}</section>`;
}
