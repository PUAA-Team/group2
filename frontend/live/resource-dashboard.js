import { e, icon, link } from "./components.js?v=stage22a-sample-scroll-2";
import { cssVar } from "./preferences.js?v=stage22a-sample-scroll-2";

const jobColors = () => ({
  succeeded: cssVar("--chart-status-succeeded", "#276d62"),
  running: cssVar("--chart-status-running", "#3b78a6"),
  queued: cssVar("--chart-status-queued", "#7b91a1"),
  failed: cssVar("--chart-status-failed", "#bf574d"),
  stopped: cssVar("--chart-status-stopped", "#a7adb4"),
  other: cssVar("--chart-status-other", "#8d96a0"),
});

const userColors = () => [1, 2, 3, 4, 5, 6].map((index, i) => cssVar(`--chart-user-${index}`,
  ["#276d62", "#3f7d91", "#4f70a0", "#7486a0", "#8f876f", "#a7adb4"][i]));

const percent = (value, total) => total > 0 ? value / total * 100 : 0;

export function formatWait(seconds) {
  const value = Math.max(0, Number(seconds) || 0);
  if (value < 60) return `${Math.floor(value)}秒`;
  if (value < 3600) return `${Math.floor(value / 60)}分钟`;
  if (value < 86400) return `${Math.floor(value / 3600)}小时${Math.floor(value % 3600 / 60)}分钟`;
  return `${Math.floor(value / 86400)}天${Math.floor(value % 86400 / 3600)}小时`;
}

function donut(slices, colors, centerValue, centerLabel, ariaLabel) {
  const total = slices.reduce((sum, item) => sum + item.count, 0);
  let offset = 0;
  const segments = slices.map((item, index) => ({ ...item, color: colors[index] })).map(item => {
    if (!item.count || !total) return "";
    const share = percent(item.count, total);
    const circle = `<circle class="resource-donut-segment" cx="96" cy="96" r="64" fill="none"
      stroke="${item.color}" stroke-width="26" pathLength="100"
      stroke-dasharray="${share} ${100 - share}" stroke-dashoffset="${-offset}"
      transform="rotate(-90 96 96)" tabindex="0" role="img"
      aria-label="${e(item.label)} ${item.count}，${share.toFixed(1)}%"><title>${e(item.label)}：${item.count}（${share.toFixed(1)}%）</title></circle>`;
    offset += share;
    return circle;
  }).join("");
  const legend = slices.map((item, index) => {
    const share = percent(item.count, total);
    return `<li class="resource-legend-row"><span class="resource-swatch" style="background:${colors[index]}"></span><span class="resource-legend-label">${e(item.label)}</span><strong>${item.count}</strong><span class="resource-legend-share">${share.toFixed(1)}%</span></li>`;
  }).join("");
  return `<div class="resource-donut-layout">
    <svg class="resource-donut" viewBox="0 0 192 192" role="img" aria-label="${e(ariaLabel)}">
      <circle cx="96" cy="96" r="64" fill="none" stroke="${cssVar("--chart-track", "#edf0f3")}" stroke-width="26"/>${segments}
      <text x="96" y="91" text-anchor="middle" class="resource-donut-value">${e(centerValue)}</text>
      <text x="96" y="113" text-anchor="middle" class="resource-donut-label">${e(centerLabel)}</text>
    </svg>
    <ul class="resource-legend">${legend}</ul>
  </div>`;
}

function panel(title, iconName, body, action = "") {
  return `<section class="resource-panel">
    <div class="resource-panel-head"><h2>${icon(iconName, 18)}<span>${e(title)}</span></h2>${action}</div>
    ${body}
  </section>`;
}

function kpis(items) {
  return `<dl class="resource-kpis">${items.map(([label, value, className = ""]) =>
    `<div><dt>${e(label)}</dt><dd class="${className}">${e(value)}</dd></div>`).join("")}</dl>`;
}

function gpuRows(models) {
  if (!models?.length) return `<div class="resource-empty">暂无真实加速卡</div>`;
  return `<div class="resource-gpu-list">${models.map(item => {
    const total = Math.max(0, Number(item.total) || 0);
    const width = value => Math.max(0, Math.min(100, percent(Number(value) || 0, total)));
    const occupied = width(item.occupied);
    const idle = width(item.idle);
    const unavailable = width(item.unavailable);
    return `<div class="resource-gpu-row">
      <div class="resource-gpu-row-head"><strong>${e(item.model)}</strong><span><b>${item.occupied} / ${item.total}</b> 已占用</span></div>
      <div class="resource-gpu-bar" role="img" aria-label="${e(item.model)}：总数 ${item.total}，已占用 ${item.occupied}，空闲 ${item.idle}，不可用 ${item.unavailable}">
        ${occupied ? `<span class="resource-gpu-segment occupied" style="width:${occupied}%"></span>` : ""}
        ${idle ? `<span class="resource-gpu-segment idle" style="width:${idle}%"></span>` : ""}
        ${unavailable ? `<span class="resource-gpu-segment unavailable" style="width:${unavailable}%"></span>` : ""}
      </div>
      <div class="resource-gpu-counts"><span>已占用 ${item.occupied}</span><span>空闲 ${item.idle}</span><span>不可用 ${item.unavailable}</span></div>
    </div>`;
  }).join("")}</div>`;
}

function queueRows(jobs) {
  if (!jobs?.length) return `<div class="resource-empty">暂无排队任务</div>`;
  return `<div class="resource-queue-list">${jobs.map(job => `<div class="resource-queue-row">
    <div class="resource-queue-main"><strong title="${e(job.name)}">${e(job.name)}</strong><span>${e(job.reason)}</span></div>
    <time title="已等待">${e(formatWait(job.waited_seconds))}</time>
  </div>`).join("")}</div>`;
}

export function renderResourceDashboard(ctx) {
  const dashboard = ctx.data?.dashboard;
  if (!dashboard) return `<div class="empty-state"><h3>暂无资源统计</h3></div>`;
  const { jobs, users, gpu, queue } = dashboard;
  const jobPalette = jobColors(), userPalette = userColors();
  const queueHref = ctx.path === "/admin/resources" ? "/admin/jobs?status=queued" : "/runs?status=queued";
  const deviceHref = `${ctx.path}?tab=devices&device_kind=cuda`;
  return `<div class="resource-dashboard">
    ${panel("作业状态", "training", donut(
      jobs.slices, jobs.slices.map(item => jobPalette[item.key] || jobPalette.other),
      jobs.total, "任务总数", "作业状态分布",
    ))}
    ${panel("用户统计", "users", donut(
      users.slices, users.slices.map((_, index) => userPalette[index % userPalette.length]),
      users.total_users, "提交用户", "提交任务数量按用户分布",
    ))}
    ${panel("加速卡资源", "resources", kpis([
      ["GPU 总数", gpu.total], ["可调度", gpu.schedulable], ["已占用", gpu.occupied],
      ["空闲", gpu.idle], ["不可用", gpu.unavailable],
    ]) + gpuRows(gpu.models), link("查看设备", deviceHref))}
    ${panel("任务排队", "audit", kpis([
      ["排队中", queue.queued], ["运行中", queue.running], ["我的排队", queue.mine],
    ]) + queueRows(queue.jobs), link("查看排队", queueHref))}
  </div>`;
}
