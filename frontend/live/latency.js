import { date, e, options } from "./components.js?v=stage20a-2";

export function latencyChart(samples, windowSize) {
  const sizes = [10, 20, 50];
  const size = sizes.includes(Number(windowSize)) ? Number(windowSize) : 20;
  const recent = samples.filter(item => Number.isFinite(item.elapsed_ms) && item.elapsed_ms >= 0).slice(-size);
  const n = recent.length;
  const picker = `<select class="select filter-select" data-query-filter="trend_size" aria-label="趋势样本数">${options(sizes.map(num => [num, `最近 ${num} 次`]), size)}</select>`;
  const heading = `<div class="section-heading"><h2>响应时间趋势</h2>${picker}</div>`;
  if (!n) return heading + '<div class="notice">暂无可用耗时，完成调用后显示趋势</div>';
  const sorted = recent.map(row => row.elapsed_ms).sort((a, b) => a - b);
  const percentile = p => sorted[Math.ceil(n * p) - 1];
  const step = 10 ** Math.max(0, Math.floor(Math.log10(Math.max(1, sorted.at(-1)))) - 1);
  const top = Math.max(4, Math.ceil(sorted.at(-1) / (4 * step)) * 4 * step);
  const points = recent.map((row, i) => ({
    x: n === 1 ? 50 : 100 * i / (n - 1), y: 100 * (1 - row.elapsed_ms / top),
    failed: row.status === "failed", time: date(row.completed_at), ms: row.elapsed_ms
  }));
  const labels = [0, 25, 50, 75, 100].map(y =>
    `<div class="latency-grid" style="top:${y}%"><span>${top * (100 - y) / 100}</span></div>`).join("");
  const line = n < 2 ? "" : `<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">` +
    `<polyline points="${points.map(p => `${p.x},${p.y}`).join(" ")}" fill="none" stroke="var(--blue)" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
  const dots = points.map(p => {
    const label = `${p.time} · ${p.failed ? "失败" : "成功"} · ${p.ms} ms`;
    return `<span class="latency-point${p.failed ? " latency-failed" : ""}" style="left:${p.x}%;top:${p.y}%;--offset:${-p.x}%" tabindex="0" role="img" aria-label="${e(label)}"></span>`;
  }).join("");
  const sameDay = points[0].time.split(" ")[0] === points.at(-1).time.split(" ")[0];
  const tick = point => e(sameDay ? point.time.split(" ").at(-1) : point.time);
  const ticks = n === 1 ? tick(points[0]) : `<span>${tick(points[0])}</span><span>${tick(points.at(-1))}</span>`;
  return heading + `<section class="latency-chart" aria-label="按完成顺序排列，耗时含排队等待">` +
    `<div class="latency-summary"><span>${n} 次调用 · 按完成顺序 · 含排队等待</span><b>P50 ${percentile(0.5)} ms</b><b>P95 ${percentile(0.95)} ms</b>` +
    (points.some(p => p.failed) ? '<span class="latency-key">◆ 失败</span>' : "") + "</div>" +
    `<div class="latency-plot">${labels}${line}${dots}</div><div class="latency-axis">${ticks}</div></section>`;
}
