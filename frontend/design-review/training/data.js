export const labels = ["科技", "财经", "体育", "教育", "文化"];
export const maxEpoch = 48;
export const runs = [
  { id: "R03", name: "余弦退火", color: "#087e70", lr: 0.003, batch: 64, decay: 10.2, floor: 0.054 },
  { id: "R02", name: "分段衰减", color: "#326bc5", lr: 0.002, batch: 32, decay: 12, floor: 0.082 },
  { id: "R01", name: "基线模型", color: "#b66a16", lr: 0.001, batch: 32, decay: 14, floor: 0.12 }
];
export const percent = n => (n * 100).toFixed(1) + "%";
export function summarize(matrix) {
  const sum = xs => xs.reduce((a, b) => a + b, 0);
  const byClass = matrix.map((row, i) => {
    const hits = row[i], support = sum(row), predicted = sum(matrix.map(x => x[i]));
    return { hits, support, precision: predicted ? hits / predicted : 0,
      recall: support ? hits / support : 0, f1: support + predicted ? 2 * hits / (support + predicted) : 0 };
  });
  const total = sum(byClass.map(x => x.support));
  return { total, byClass, accuracy: total ? sum(byClass.map(x => x.hits)) / total : 0,
    macro: sum(byClass.map(x => x.f1)) / byClass.length };
}

// 每一轮都有完整的合成验证集，固定每类 200 条，误分数按混淆比例分配。
function confusion(rate) {
  const weights = [[0,6,1,2,1],[5,0,1,3,1],[2,1,0,2,5],[1,2,1,0,6],[1,1,2,6,0]];
  return weights.map((row, i) => {
    const mistakes = Math.round(200 * rate * [1, 1.12, 0.64, 1.22, 1.02][i]);
    let accumulated = 0;
    return row.map((w, j) => {
      const start = Math.round(accumulated * mistakes / 10);
      accumulated += w;
      return i === j ? 200 - mistakes : Math.round(accumulated * mistakes / 10) - start;
    });
  });
}

function series(run, index) {
  let elapsed = 0;
  return Array.from({ length: maxEpoch }, (_, i) => {
    const epoch = i + 1, t = i / (maxEpoch - 1);
    const noise = Math.sin(2.4 * i + index) * 0.52 + Math.cos(i * 1.25 + index) * 0.48;
    const gap = Math.exp(-i / run.decay);
    const rate = run.floor + 0.57 * gap + noise * (0.009 + gap * 0.038);
    const matrix = confusion(rate);
    const stats = summarize(matrix);
    const lr = run.lr * [0.05 + 0.475 * (1 + Math.cos(Math.PI*t)), i < 16 ? 1 : i < 32 ? 0.5 : 0.15, 1][index];
    const seconds = Math.round(33 + index * 6 + noise * 4 + 3 * Math.cos(i));
    elapsed += seconds;
    return { epoch, step: epoch * (9600 / run.batch), matrix, ...stats, elapsed,
      loss: 1.42 * Math.exp(-i / (run.decay - 1)) + run.floor * 1.55 + noise * 0.016,
      valLoss: 1.38 * gap + run.floor * 2.8 + noise * (0.033 + gap * 0.08),
      trainAcc: 1 - run.floor * 0.53 - 0.57 * Math.exp(-i / (run.decay - 1)) - noise * 0.01,
      lr, speed: 9600 / seconds, gpu: 0.82 + 0.1 * noise + Math.sin(i * 0.75) * 0.06,
      vram: 0.61 + 0.055 * Math.sin(i / 5) + noise * 0.014,
      cpu: 0.36 + 0.072 * Math.sin(i) + noise * 0.04, ram: 0.48 + 0.045 * t + noise * 0.015 };
  });
}
export const history = runs.map(series);
export function smooth(values, weight) {
  let previous;
  return values.map(n => {
    previous = previous === undefined ? n : (1 - weight) * n + weight * previous;
    return previous;
  });
}
export const metrics = {
  loss: "训练损失", valLoss: "验证损失", trainAcc: "训练准确率", accuracy: "验证准确率",
  macro: "Macro F1", lr: "学习率", speed: "吞吐量", gpu: "GPU", vram: "显存", cpu: "CPU", ram: "内存"
};
export function format(key, n) {
  if (["accuracy", "trainAcc", "gpu", "vram", "cpu", "ram"].includes(key)) return percent(n);
  if (key === "speed") return Math.round(n) + " 条/秒";
  if (key === "lr") return n.toFixed(6);
  return n.toFixed(4);
}
export function csv(indices, epoch) {
  const keys = Object.keys(metrics);
  const rows = [["实验", "Epoch", "Step", "累计秒数", ...Object.values(metrics)]];
  for (const index of indices) {
    for (const row of history[index].slice(0, epoch)) {
      rows.push([runs[index].id, row.epoch, row.step, row.elapsed, ...keys.map(k => +row[k].toFixed(8))]);
    }
  }
  return rows.map(x => x.join(",")).join("\r\n");
}
