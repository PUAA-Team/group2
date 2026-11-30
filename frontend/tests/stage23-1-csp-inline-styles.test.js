// Stage 23-1 CSP 去掉 style-src 'unsafe-inline'：live/ 全部行内样式迁走，
// 进度条宽度改 data-progress + 渲染后 CSSOM 赋值，图表图例颜色改
// data-palette/data-line 的 CSS 规则，静态间距改 CSS 类；
// 两个 nginx 模板的 CSP 收紧为 style-src 'self'。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { applyProgressWidths, progressBar } from "../live/components.js";
import { dataProgress, renderDataWorkflow } from "../live/data-workflows.js";
import { renderAnnotation } from "../live/annotation-view.js";
import { renderCompute } from "../live/compute.js";
import { renderTrainingDetail } from "../live/job-detail.js";
import { historyHtml } from "../live/governance.js";
import { metricChart } from "../live/workflows.js";

const liveDir = join(dirname(fileURLToPath(import.meta.url)), "..", "live");
const workspace = { id: "w1", name: "研发组", owner_id: "u1" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "",
  session: { user: { id: "u1", display_name: "管理", account: "admin", is_admin: true },
    access: { actions: ["resources.manage", "training.read", "training.write", "datasets.read", "datasets.write", "assistants.use"], quota: {}, role: "admin" } },
  access: { actions: ["resources.manage", "training.read", "training.write", "datasets.read", "datasets.write", "assistants.use"], quota: {}, role: "admin" },
  templates: [], groups: [], data: {} };

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  assert.ok(!html.includes('style="'), `${label} 仍有行内样式属性`);
  return html;
}

test("progressBar：输出 data-progress 而非行内宽度，越界值夹取到 0–100", () => {
  assert.equal(progressBar(45), '<span class="live-progress"><span data-progress="45"></span></span>');
  assert.equal(progressBar(0), '<span class="live-progress"><span data-progress="0"></span></span>');
  assert.equal(progressBar(100), '<span class="live-progress"><span data-progress="100"></span></span>');
  assert.ok(progressBar(150).includes('data-progress="100"'), "超过 100 应夹取到 100");
  assert.ok(progressBar(-5).includes('data-progress="0"'), "小于 0 应夹取到 0");
  assert.ok(progressBar("xx").includes('data-progress="0"'), "非法输入应回落到 0");
  assert.ok(!progressBar(45).includes("style="), "不应输出行内样式");
});

test("applyProgressWidths：经 CSSOM 赋值宽度，非法值跳过、缺失根节点不抛错", () => {
  const made = value => ({ dataset: { progress: String(value) }, style: {} });
  const a = made(45), b = made(150), c = made("xx");
  const root = { querySelectorAll: () => [a, b, c] };
  applyProgressWidths(root);
  assert.equal(a.style.width, "45%");
  assert.equal(b.style.width, "100%", "越界值赋值时同样夹取");
  assert.equal(c.style.width, undefined, "非法值不应写入宽度");
  assert.doesNotThrow(() => applyProgressWidths(null), "无根节点不应抛错");
  assert.doesNotThrow(() => applyProgressWidths({}), "无 querySelectorAll 不应抛错");
});

test("资源监控设备卡片：进度条用 data-progress，渲染 HTML 无行内样式", () => {
  const node = { id: "nod_1", name: "GPU 开发机", workspace_id: "w1", status: "在线", slots: 2,
    inventory: { hostname: "host", platform: "Windows", cpu_count: 8, memory_mb: 16000, runtime: { cuda_available: true, torch_version: "2.5" } },
    devices: [
      { id: "dev_gpu", name: "RTX 4060", kind: "cuda", hardware_id: "GPU-1111", purpose: "training", present: true, memory_mb: 8188, metrics: { utilization: 45, used_memory_mb: 4094 }, status: "占用", reserved_execution_id: "exe_1" },
      { id: "dev_cpu", name: "CPU", kind: "cpu", hardware_id: "CPU-2222", purpose: "shared", present: true, memory_mb: 16000, metrics: { utilization: null, used_memory_mb: null }, status: "空闲" },
    ] };
  const ctx = { ...base, path: "/admin/resources",
    data: { data: [node], runtime: { local_enabled: true, runtimes: [] } } };
  const html = check(renderCompute(ctx), "资源监控设备卡片");
  assert.ok(html.includes('data-progress="45"'), "利用率进度条应为 data-progress 45");
  assert.ok(html.includes('data-progress="50"'), "显存用量进度条应为 data-progress 50");
  assert.ok(!html.includes('data-progress="0"'), "未上报的设备不应输出 0% 进度条");
});

test("节点接入页：连接操作区间距改 CSS 类，渲染 HTML 无行内样式", () => {
  const ctx = { ...base, path: "/admin/resources", params: new URLSearchParams("tab=connect"),
    resourceConnection: { id: "c1", display_command: "join xxx" },
    data: { data: [], connectionReceipt: { status: "等待连接" } } };
  const html = check(renderCompute(ctx), "节点接入页");
  assert.ok(html.includes('class="heading-actions heading-actions-spaced"'), "间距应由 CSS 类承担");
});

test("标注详情与数据处理：进度条用 data-progress，总数缺失仍显示占位", () => {
  const ctx = { ...base, path: "/annotation/a1", data: { id: "a1", name: "标注任务", version_id: "v1", status: "open",
    counts: { approved: 1, total: 3 }, can_edit: true, can_review: true,
    dataset: { id: "d1", name: "图像", task_type: "text_classification" }, source_version: { number: 1 }, labels: ["猫", "狗"],
    samples: [{ index: 0, source: { text: "样本", label: "猫" }, result: { state: "approved", value: "猫", revision: 1 } }],
    pagination: { page: 1, page_size: 20, total: 3 } } };
  const html = check(renderAnnotation(ctx), "标注详情");
  assert.ok(html.includes('data-progress="33"'), "已审核 1/3 应为 data-progress 33");
  assert.ok(html.includes("已审核 1/3"), "已审核数值应保留");
  const done = dataProgress(30, 40);
  assert.ok(done.html.includes('data-progress="75"') && done.html.includes("30/40"), "数据处理进度应为 data-progress 75");
  assert.ok(!done.html.includes("style="), "数据处理进度不应有行内样式");
  assert.equal(dataProgress(0, 0), "—", "总数缺失仍显示占位");
});

test("训练详情：当前进度用 data-progress，渲染 HTML 无行内样式", () => {
  const job = { id: "j1", name: "视觉重做验收", kind: "train", status: "succeeded", task_type: "text_classification",
    model_version_id: "m1", dataset_version_id: "d1", config: { epochs: 10, batch_size: 32, learning_rate: 0.001 },
    snapshot: {}, result: { accuracy: 0.9, macro_f1: 0.85, validation_loss: 1.23456 },
    queue_reason: null, error: null, execution: { started_at: "2026-11-27T00:00:00Z", finished_at: "2026-11-27T01:00:00Z" },
    artifact_sha256: "abc", artifact_bytes: 2048, output_model_version_id: "mv1", created_at: "2026-11-27T00:00:00Z" };
  const ctx = { ...base, params: new URLSearchParams("tab=overview"), data: { item: job,
    events: [{ type: "metric", payload: { epoch: 3, loss: 1.2, val_loss: 1.1 } }],
    options: { models: [{ id: "m1", name: "文本模型", version: "v1" }], datasets: [{ id: "d1", name: "文本数据", number: 2 }] } } };
  const html = check(renderTrainingDetail(ctx, metricChart), "训练详情");
  assert.ok(html.includes('data-progress="30"'), "第 3/10 轮应为 data-progress 30");
  assert.ok(html.includes("第 3 / 10 轮"), "当前进度文字应保留");
});

test("历史监控与指标图：图例颜色由 CSS 规则承担，渲染 HTML 无行内样式", () => {
  const points = [0, 1, 2].map(i => ({ at: `2026-11-27T0${i}:00:00Z`, utilization: 20 + i * 10, used_memory_mb: 100 + i * 10, memory_mb: 1000 }));
  const html = check(historyHtml({ points, sampling_seconds: 60, stride: 1 }, "cpu"), "历史监控");
  assert.ok(html.includes('data-palette="history" data-line="0"'), "利用率图例应带 history 色板序号 0");
  assert.ok(html.includes('data-palette="history" data-line="1"'), "内存图例应带 history 色板序号 1");
  assert.ok(html.includes('stroke="#1664c0"'), "折线颜色应保持原值");
  const chart = check(metricChart(
    [{ type: "metric", payload: { epoch: 1, loss: 1.2 } }, { type: "metric", payload: { epoch: 2, loss: 1.0 } }],
    ["loss"], "训练损失"), "指标图");
  assert.ok(chart.includes('data-palette="metric" data-line="0"'), "指标图图例应带 metric 色板序号 0");
  const css = readFileSync(join(liveDir, "live.css"), "utf8");
  for (const [palette, line, color] of [["history", "0", "#1664c0"], ["history", "1", "#276d62"], ["metric", "0", "#176bc1"], ["metric", "1", "#198a71"]]) {
    assert.ok(css.includes(`.chart-legend[data-palette="${palette}"][data-line="${line}"] { --line:${color}; }`), `live.css 应有 ${palette}/${line} 的图例颜色规则`);
  }
  const consoleCss = readFileSync(join(liveDir, "console.css"), "utf8");
  assert.ok(consoleCss.includes(".heading-actions-spaced{margin-top:20px}"), "console.css 应有间距类规则");
});

test("live/ 全量扫描：任一 JS/HTML 文件不得含有行内样式", () => {
  const files = [];
  const walk = dir => readdirSync(dir, { withFileTypes: true }).forEach(entry => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) walk(path);
    else if (entry.name.endsWith(".js") || entry.name.endsWith(".html")) files.push(path);
  });
  walk(liveDir);
  const offenders = files.filter(file => {
    const text = readFileSync(file, "utf8");
    return text.includes('style="') || text.includes("<style");
  });
  assert.deepEqual(offenders, [], "live/ 仍有行内样式文件");
});
