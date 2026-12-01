// 训练曲线（stage57-3）：对比页双作业叠加图 + mock 作业确定性曲线。
// 轻量 SVG，不引重型图表库；几何口径与 workflows.js 的 metricChart 一致
//（600×210、左右边距 52/26、上下边距 29/33），两图并排时视觉统一。
import { e, tag } from "./components.js?v=stage61-1";

const CHART_COLORS = ["#176bc1", "#198a71"];

// 60-3：曲线指标中文标签（已知指标沿用 22-6 口径——与 results.js 的 METRICS
// 同值，另补 val_loss/val_accuracy；未知指标显示原键名）。
const CURVE_METRIC_LABELS = { loss: "Loss", val_loss: "验证 Loss", accuracy: "准确率",
  val_accuracy: "验证准确率", macro_f1: "Macro F1", validation_loss: "验证 Loss",
  perplexity: "困惑度", samples: "样本数", training_samples: "训练样本",
  validation_samples: "验证样本", response_tokens: "响应 Token" };

export function curveMetricLabel(key) {
  if (CURVE_METRIC_LABELS[key]) return CURVE_METRIC_LABELS[key];
  if (key.startsWith("val_")) {
    const label = CURVE_METRIC_LABELS[key.slice(4)];
    if (label) return /[一-鿿]/.test(label[0]) ? `验证${label}` : `验证 ${label}`;
  }
  return key;
}

export function curveCompareTitle(key) {
  // 对比页图标题：中文标签后直接接“对比”（准确率对比），英文/数字标签后
  // 空一格再接“对比”（Loss 对比、f1 对比），与 57-2 两图标题口径一致。
  const label = curveMetricLabel(key);
  return /[一-鿿]$/.test(label) ? `${label}对比` : `${label} 对比`;
}

// 60-3：曲线指标配对——训练键与其 val_ 对照键成一对画在一张图上（实线
// 训练值、虚线验证值，57-2 口径）；只有 val_ 一侧时该键自成一对、只画虚线。
// 排序：loss、accuracy 在前（与 57-2 两图顺序一致），其余键按字母序。
const CURVE_KEY_ORDER = ["loss", "accuracy"];

function numericKeys(series) {
  const keys = new Set();
  for (const point of series || []) {
    for (const [key, value] of Object.entries(point || {})) {
      if (key !== "epoch" && key !== "step" && Number.isFinite(value)) keys.add(key);
    }
  }
  return keys;
}

function orderKeys(keys) {
  const rank = key => { const index = CURVE_KEY_ORDER.indexOf(key); return index === -1 ? CURVE_KEY_ORDER.length : index; };
  return [...keys].sort((a, b) => rank(a) - rank(b) || (a < b ? -1 : a > b ? 1 : 0));
}

function pairsFromKeys(keys) {
  const pairs = [];
  for (const key of orderKeys(keys)) {
    if (key.startsWith("val_")) continue; // val_ 键随其训练键成对，不单独成图
    pairs.push({ key, valKey: keys.has(`val_${key}`) ? `val_${key}` : null });
  }
  for (const key of orderKeys(keys)) {
    // 训练键不存在、只有 val_ 一侧的指标：自成一对，只画虚线。
    if (key.startsWith("val_") && !keys.has(key.slice(4))) pairs.push({ key, valKey: null, valOnly: true });
  }
  return pairs;
}

export function curveMetricPairs(series) {
  // 单条作业的指标配对：该作业指标事件里出现过的全部数值指标。
  return pairsFromKeys(numericKeys(series));
}

export function sharedCurveMetrics(seriesA, seriesB) {
  // 两条作业共有的指标配对：训练键须在两条作业里都有有限值；只有 val_
  // 一侧的指标须在两条作业里都有才自成一对；val_ 对照键有一方有值即画虚线。
  const keysA = numericKeys(seriesA), keysB = numericKeys(seriesB);
  const shared = new Set([...keysA].filter(key => keysB.has(key)));
  const pairs = [];
  for (const key of orderKeys(shared)) {
    if (key.startsWith("val_")) continue;
    pairs.push({ key, valKey: (keysA.has(`val_${key}`) || keysB.has(`val_${key}`)) ? `val_${key}` : null });
  }
  for (const key of orderKeys(shared)) {
    if (key.startsWith("val_") && !shared.has(key.slice(4))) pairs.push({ key, valKey: null, valOnly: true });
  }
  return pairs;
}

function hash01(text) {
  // FNV-1a 32 位哈希 → mulberry32：同一字符串每次得到同一伪随机数，
  // 不同字符串（不同作业/不同轮次）得到不同抖动。
  let hash = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) { hash ^= text.charCodeAt(i); hash = Math.imul(hash, 0x01000193); }
  let state = hash >>> 0;
  state = (state + 0x6D2B79F5) >>> 0;
  let t = state;
  t = Math.imul(t ^ (t >>> 15), t | 1);
  t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
}

export function mockCurvePoints(job) {
  // mock 作业无指标事件时的确定性曲线：与 worker mock_trainer.mock_curve
  // 同形状（loss 单调下降、accuracy 单调上升），每轮用 (seed, epoch) 独立
  // 播种、抖动 ±0.01 只影响本轮数值；同一作业每次渲染一致。
  // 只给已完成的 mock 作业补曲线：草稿/排队/运行中的作业不编造
  //（运行中事件会陆续到；失败/停止的作业曲线不完整，不补全）。
  const epochs = Number(job.config?.epochs);
  if (!(job.is_mock || job.result?.mock) || job.status !== "succeeded" || !Number.isFinite(epochs) || epochs < 1) return [];
  const seed = job.config?.seed ?? job.id;
  const points = [];
  for (let epoch = 1; epoch <= epochs; epoch++) {
    const jitter = (hash01(`mock-curve:${seed}:${epoch}`) - 0.5) * 0.02;
    const progress = epoch / epochs;
    const loss = Math.round((2.3 * (1 - progress) ** 1.5 + 0.12 + jitter) * 10000) / 10000;
    const accuracy = Math.round(Math.min(0.99, 0.45 + 0.5 * progress + jitter) * 10000) / 10000;
    points.push({ epoch, loss, val_loss: Math.round((loss + 0.05) * 10000) / 10000,
      accuracy, val_accuracy: Math.round(Math.max(0, accuracy - 0.03) * 10000) / 10000 });
  }
  return points;
}

export function mockCurveEvents(job) {
  // 详情页复用：把确定性曲线点列包成与真实事件同形的 metric 事件，
  // 可直接传给 metricChart；无曲线时返回空数组（不渲染）。
  return mockCurvePoints(job).map(payload => ({ type: "metric", payload }));
}

export function compareChart(seriesA, seriesB, key, title, nameA, nameB, demoA = false, demoB = false) {
  // 两条作业同一指标画在同一张 SVG 上：实线为训练值、虚线为验证值，
  // A 蓝 B 绿（与 metricChart 同口径）；任一作业走确定性曲线时图例旁打“演示曲线”。
  // 60-3：key 也可为只有 val_ 一侧的指标（此时只画虚线）；对照键一方缺失时只画实线。
  const valOnly = key.startsWith("val_");
  const trainKey = valOnly ? null : key;
  const valKey = valOnly ? key : `val_${key}`;
  const fields = [trainKey, valKey].filter(Boolean);
  const collect = series => series.flatMap(point => fields.map(field => point[field]).filter(Number.isFinite));
  const values = [...collect(seriesA), ...collect(seriesB)];
  if (!values.length) return `<section class="execution-chart"><h2>${e(title)}</h2><div class="empty-state">暂无指标</div></section>`;
  const max = Math.max(...values, 0.01) * 1.12, min = Math.min(0, ...values), width = 600, height = 210;
  const epochs = [...new Set([...seriesA, ...seriesB].map(point => point.epoch))].sort((a, b) => a - b);
  const x = epoch => 52 + (epochs.length <= 1 ? 261 : epochs.indexOf(epoch) / (epochs.length - 1) * 522);
  const y = value => 177 - (value - min) / (max - min) * 148;
  const line = (series, field, color, dashed) => {
    const points = series.filter(point => Number.isFinite(point[field]))
      .map(point => `${x(point.epoch)},${y(point[field])}`).join(" ");
    return points ? `<polyline fill="none" stroke="${color}" stroke-width="2.4"${dashed ? ' stroke-dasharray="5 4"' : ""} points="${points}"/>` : "";
  };
  const dots = (series, field, color) => series.filter(point => Number.isFinite(point[field]))
    .map(point => `<circle cx="${x(point.epoch)}" cy="${y(point[field])}" r="3.2" fill="${color}"><title>Epoch ${e(point.epoch)} · ${e(field)} ${e(point[field])}</title></circle>`).join("");
  const lines = [seriesA, seriesB].map((series, index) =>
    (trainKey ? line(series, trainKey, CHART_COLORS[index], false) : "") + line(series, valKey, CHART_COLORS[index], true) +
    (trainKey ? dots(series, trainKey, CHART_COLORS[index]) : "") + dots(series, valKey, CHART_COLORS[index])).join("");
  // 图表头下方给出两条作业最新一轮的数值，读图不用再逐点悬停估算。
  const summary = [[seriesA, nameA], [seriesB, nameB]].map(([series, name]) => {
    const row = series.at(-1);
    if (!row) return null;
    const text = fields.map(field => Number.isFinite(row[field]) ? `${field} ${row[field].toFixed(4)}` : null).filter(Boolean).join(" · ");
    return text ? `${name}（Epoch ${row.epoch}）：${text}` : null;
  }).filter(Boolean).join("；");
  const summaryHtml = summary ? `<div class="chart-summary">最新：${e(summary)}</div>` : "";
  const legend = (name, index, demo) => `<span class="chart-legend" data-palette="metric" data-line="${index}">${e(name)}${demo ? "（演示曲线）" : ""}</span>`;
  return `<section class="execution-chart"><div class="section-heading"><h2>${e(title)}</h2><div class="heading-actions">${legend(nameA, 0, demoA)}${legend(nameB, 1, demoB)}${demoA || demoB ? tag("演示曲线") : ""}</div></div>${summaryHtml}<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${e(title)}">${[0, 1, 2, 3].map(i => `<line x1="52" y1="${29 + i * 49.3}" x2="574" y2="${29 + i * 49.3}" stroke="#e6eaf0"/><text x="43" y="${34 + i * 49.3}" text-anchor="end">${(max - (max - min) * i / 3).toFixed(2)}</text>`).join("")}${lines}<text x="52" y="203">Epoch ${e(epochs[0])}</text><text x="574" y="203" text-anchor="end">${e(epochs.at(-1))}</text></svg></section>`;
}
