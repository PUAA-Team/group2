// Stage 22-6 智能辅助、评估对比与结果详情视觉重做：智能辅助列表对象省略与
// 连接名·模型、详情 Token 统计条、日志原因编号卡片、参数建议中文标签；
// 评估对比最佳值高亮（越高/越低越好）、混淆矩阵对角线强调；
// 评估报告总体指标统计条、F1 最低类别标注、报告内混淆矩阵。
import test from "node:test";
import assert from "node:assert/strict";
import { renderAssistant } from "../live/assistant.js";
import { renderEvaluationReport, renderResults } from "../live/results.js";

const workspace = { id: "w1", name: "研发组" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "", groups: [],
  session: { user: { id: "u1", display_name: "管理", account: "admin", is_admin: true } },
  access: { actions: ["models.write", "datasets.write", "training.read", "training.write", "services.write", "assistants.use"], quota: {}, role: "admin" },
  templates: [] };
const LONG = "a".repeat(200);
const pagination = { total: 2, page: 1, page_size: 20 };

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("智能辅助列表：对象超长省略、连接显示名·模型、过期预览打标记", () => {
  const ctx = { ...base, path: "/assistants", data: { data: [
    { id: "r1", purpose: "logs", status: "preview", created_by: "u1", expired: true,
      source: { job: { name: `超长训练任务${LONG}` } }, preview: { connection: { name: "主连接", model: "qwen-max" } }, created_at: "2026-11-27T00:00:00Z" },
    { id: "r2", purpose: "parameters", status: "succeeded", created_by: "u1",
      source: { job: { name: "短任务" } }, preview: {}, created_at: "2026-11-27T00:00:00Z" },
  ], pagination } };
  const html = check(renderAssistant(ctx), "智能辅助列表");
  assert.ok(html.includes(`class="live-source"`) && html.includes(`title="超长训练任务${LONG}"`), "超长对象名应省略并悬停查看");
  assert.ok(html.includes("主连接 · qwen-max"), "模型连接应同时显示名称与模型");
  assert.ok(html.includes("预览已过期"), "过期预览应在状态列打标记");
  assert.ok(html.includes('title="—">—</span>'), "无连接的请求应显示缺失占位");
});

test("智能辅助详情：Token 用量改为中文统计条，参数建议用中文标签", () => {
  const ctx = { ...base, path: "/assistants/r1", data: { id: "r1", purpose: "parameters", status: "succeeded", created_by: "u1",
    source: { job: { name: "任务" } }, preview: { connection: { name: "主连接", model: "qwen-max" }, text: "外发" },
    usage: { prompt_tokens: 120, completion_tokens: 80, total_tokens: 200 },
    result: { suggestions: [{ field: "epochs", value: 5, reason: "更充分" }, { field: "learning_rate", value: 0.001, reason: "更稳定" }] } } };
  const html = check(renderAssistant(ctx), "智能辅助参数详情");
  assert.ok(html.includes('class="live-stat-strip"'), "Token 用量应渲染为数字统计条");
  assert.ok(html.includes("提示 Token") && html.includes("<strong>120</strong>"), "统计条应有中文标签与数值");
  assert.ok(html.includes("总 Token") && html.includes("<strong>200</strong>"), "总 Token 应在统计条内");
  assert.ok(!html.includes("prompt_tokens"), "用量不应再裸露英文字段名");
  assert.ok(html.includes("训练轮次") && html.includes("学习率"), "参数建议表应使用中文标签");
  assert.ok(!html.includes(">Epochs<") && !html.includes(">Learning rate<"), "参数建议表不应再出现英文标签");
});

test("智能辅助日志详情：可能原因改为编号卡片，缺失证据与步骤有兜底", () => {
  const ctx = { ...base, path: "/assistants/r1", data: { id: "r1", purpose: "logs", status: "succeeded", created_by: "u1",
    source: { job_id: "j1", job: { name: "任务" } }, preview: { text: "日志" },
    result: { summary: "摘要", causes: [
      { reason: "显存不足", evidence: [12, 13], steps: ["减小批量", "换小模型"] },
      { reason: "原因不明" },
    ] } } };
  const html = check(renderAssistant(ctx), "智能辅助日志详情");
  assert.ok(html.includes('class="live-cause"'), "可能原因应渲染为卡片");
  assert.ok(html.includes("<h3>原因 1</h3>") && html.includes("<h3>原因 2</h3>"), "原因卡片应编号");
  assert.ok(html.includes("<li>减小批量</li>") && html.includes("<li>换小模型</li>"), "排查步骤应为有序列表");
  assert.ok(html.includes("共 2 个"), "原因区应标注总数");
  assert.ok(html.includes("无日志序号") && html.includes("暂无排查步骤"), "缺失证据与步骤应有兜底文案");
});

test("评估对比：最佳值高亮按方向取，单模型与样本数不标注", () => {
  const ctx = { ...base, path: "/evaluation/compare", data: { task_type: "text_classification",
    dataset: { id: "d1", name: "数据", number: 1 }, config: {},
    items: [
      { id: "j1", name: "模型A", model_id: "m1", model_name: "模型A", model_version: "v1", created_at: "2026-11-27T00:00:00Z",
        metrics: { accuracy: 0.9, loss: 0.5, samples: 100 }, labels: ["正", "负"], confusion_matrix: [[8, 2], [1, 9]], errors_available: true },
      { id: "j2", name: "模型B", model_id: "m1", model_name: "模型B", model_version: "v2", created_at: "2026-11-27T00:00:00Z",
        metrics: { accuracy: 0.8, loss: 0.8, samples: 200 }, labels: ["正", "负"], confusion_matrix: [[7, 3], [2, 8]], errors_available: false },
    ] } };
  const html = check(renderResults(ctx), "评估对比");
  assert.ok(html.includes('<strong class="live-best" title="本组最佳">90.00%</strong>'), "准确率最高者应高亮");
  assert.ok(!html.includes('<strong class="live-best" title="本组最佳">80.00%</strong>'), "准确率较低者不应高亮");
  assert.ok(html.includes('<strong class="live-best" title="本组最佳">0.5000</strong>'), "Loss 最低者应高亮");
  assert.ok(!html.includes('<strong class="live-best" title="本组最佳">0.8000</strong>'), "Loss 较高者不应高亮");
  assert.ok(!html.includes('<strong class="live-best" title="本组最佳">100</strong>'), "样本数不参与最佳比较");
  assert.ok(html.includes('class="live-matrix-diag">8</span>') && html.includes('class="live-matrix-diag">9</span>'), "混淆矩阵对角线应强调");
  assert.ok(!html.includes('class="live-matrix-diag">2</span>'), "非对角线不应强调");
  const single = { ...base, path: "/evaluation/compare", data: { ...ctx.data, items: [ctx.data.items[0]] } };
  assert.ok(!check(renderResults(single), "单模型对比").includes("live-best"), "只有一个模型时无比较对象，不应标注最佳");
});

test("评估报告：总体指标统计条、F1 最低类别标注、报告内混淆矩阵", () => {
  const ctx = { ...base, data: { evaluationSummary: { job_id: "j1",
    metrics: { accuracy: 0.9, macro_f1: 0.85, loss: 0.42, samples: 100 },
    per_class: [
      { label: "正", precision: 0.9, recall: 0.8, f1: 0.84, support: 10 },
      { label: "负", precision: 0.7, recall: 0.6, f1: 0.65, support: 8 },
    ],
    labels: ["正", "负"], confusion_matrix: [[8, 2], [3, 5]] } } };
  const html = check(renderEvaluationReport(ctx), "评估报告");
  assert.ok(html.includes('class="live-stat-strip"'), "总体指标应渲染为数字统计条");
  assert.ok(html.includes("准确率") && html.includes("<strong>90.00%</strong>"), "统计条应含准确率百分比");
  assert.ok(html.includes("样本数") && html.includes("<strong>100</strong>"), "统计条应含样本数");
  assert.ok(html.includes('class="live-worst"') && html.includes("65.00%"), "F1 最低类别应标注");
  assert.ok(html.includes("F1 最低类别：负（65.00%）"), "报告应给出最弱类别提示");
  assert.ok(html.includes("混淆矩阵") && html.includes('class="live-matrix-diag">8</span>'), "报告应含混淆矩阵且对角线强调");
  const llm = check(renderEvaluationReport({ ...base, data: { evaluationSummary: { job_id: "j2", metrics: { perplexity: 12.5 }, per_class: null } } }), "LLM 评估报告");
  assert.ok(llm.includes("困惑度") && !llm.includes("F1 最低类别"), "无逐类指标时只出统计条，不标注最弱类别");
});
