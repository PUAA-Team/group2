// 长耗时任务轻量自动刷新：仅在当前页存在运行中任务且开关开启时轮询；
// 已结束任务停止轮询；轮询失败静默跳过，不打断页面、不覆盖已有数据。
export const AUTO_REFRESH_INTERVAL_MS = 3000;
const ACTIVE_JOB = ["queued", "preparing", "running", "ready", "stopping"];
const ACTIVE_OPERATION = ["queued", "running"];
const ACTIVE_ASSISTANT = ["queued", "running"];

// 当前页是否存在进度还会变化的任务：运行中作业、排队/运行中的数据处理、
// 进行中的标注批次、排队/进行中的智能辅助请求、已预留执行的计算设备；
// 服务调用等待回包（pendingCall）时也继续轮询。
export function hasRunningTask(ctx) {
  if (ctx.pendingCall) return true;
  const path = ctx.path || "";
  // 详情页：作业/数据处理包在 data.item 里，标注批次与智能辅助请求本身就是 data。
  const status = ctx.data?.item?.status ?? ctx.data?.status;
  if (typeof status === "string") {
    if (path.startsWith("/annotation/")) return status === "open";
    if (path.startsWith("/data-operations/")) return ACTIVE_OPERATION.includes(status);
    if (path.startsWith("/assistants/")) return ACTIVE_ASSISTANT.includes(status);
    return ACTIVE_JOB.includes(status);
  }
  const rows = ctx.data?.data;
  if (Array.isArray(rows)) {
    if (path === "/monitor" || path === "/admin/resources")
      return rows.some(node => (node.devices || []).some(device => device.reserved_execution_id));
    return rows.some(row => ACTIVE_JOB.includes(row.status) || ACTIVE_OPERATION.includes(row.status)
      || ACTIVE_ASSISTANT.includes(row.status) || row.status === "open");
  }
  return false;
}

// 详情页操作区的自动刷新开关：仅在存在运行中任务时出现，默认开启，
// 状态记入偏好（preferences.js 的 autoRefresh），关闭后整站轮询都停。
export function autoRefreshControl(ctx) {
  if (!hasRunningTask(ctx)) return "";
  const on = ctx.ui?.autoRefresh !== false;
  return `<label class="live-autorefresh"><input type="checkbox" data-auto-refresh${on ? " checked" : ""}/>自动刷新</label>`;
}
