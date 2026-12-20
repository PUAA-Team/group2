import { e, options } from "./components.js?v=stage20a-2";

export function comparisonDownloads(ctx, items, baseline) {
  if (!baseline || items.length < 2) return "";
  const params = new URLSearchParams({ baseline: baseline.id });
  items.forEach(item => params.append("ids", item.id));
  const path = `/api/v1/workspaces/${encodeURIComponent(ctx.workspace.id)}/evaluation-comparison/export?${params}`;
  return ["csv", "json"].map(type =>
    `<a class="btn btn-secondary" href="${e(path)}&amp;format=${type}">导出 ${type.toUpperCase()}</a>`).join("");
}

export function versionOrder(items) {
  return [...items].sort((a, b) => (a.version_created_at || "").localeCompare(b.version_created_at || "") ||
    (a.created_at || "").localeCompare(b.created_at || "") || a.id.localeCompare(b.id));
}

export function evaluationTrend(items, baseline, metrics, names, format, requested) {
  const available = metrics.filter(key => !["response_tokens", "samples"].includes(key) &&
    items.some(row => Number.isFinite(row.metrics[key])));
  if (!available.length || items.length < 2) return "";
  const key = available.includes(requested) ? requested : available[0];
  const values = items.map(row => row.metrics[key]);
  const valid = values.filter(Number.isFinite);
  const higher = ["accuracy", "macro_f1"].includes(key);
  const top = higher ? 1 : Math.max(1, ...valid) * 1.1;
  const best = higher ? Math.max(...valid) : Math.min(...valid);
  const points = values.map((value, i) => ({
    x: 100 * (i + 0.5) / values.length, y: Number.isFinite(value) ? 100 * (1 - value / top) : null
  }));
  const lines = points.slice(1).map((b, i) => {
    const a = points[i];
    return a.y == null || b.y == null ? "" :
      `<line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" vector-effect="non-scaling-stroke"/>`;
  }).join("");
  const marks = points.map(({ x, y }, i) => y == null ? "" :
    `<span class="trend-mark${items[i] === baseline ? " trend-reference" : ""}" style="left:${x}%;top:${y}%"></span>`).join("");
  const labels = items.map((item, i) => {
    const version = item.model_version || item.name || item.id;
    const bestLabel = valid.length >= 2 && values[i] === best && valid.some(v => v !== best) ? " · 最优" : "";
    return `<a href="#/runs/${encodeURIComponent(item.id)}" title="${e(item.name)}">
      <strong>${format(key, values[i])}${bestLabel}</strong><span>${e(version)}</span>
      <small>${item === baseline ? "基准 · " : ""}${e(item.name || item.id)}</small></a>`;
  }).join("");
  return `<section class="evaluation-trend"><div class="section-heading"><h2>版本性能趋势</h2>
    <select class="select filter-select" aria-label="趋势指标" data-query-filter="trend_metric">${options(available.map(k => [k, names[k]]), key)}</select></div>
    <div class="trend-caption">按版本登记时间排列 · ${names[key]}${higher ? "越高越好" : "越低越好"}${valid.length !== values.length ? " · 缺失值不连线" : ""}</div>
    <div class="trend-scroll"><div style="min-width:${items.length * 106}px">
    <div class="trend-plot" aria-hidden="true"><svg viewBox="0 0 100 100" preserveAspectRatio="none">${lines}</svg>${marks}</div>
    <div class="trend-labels" style="grid-template-columns:repeat(${items.length},minmax(0,1fr))">${labels}</div></div></div></section>`;
}
