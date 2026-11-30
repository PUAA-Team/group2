// Stage 22-5 训练列表、向导与作业筛选视觉重做：列表新增数据集与耗时列、
// 名称超长省略悬停查看、筛选工具栏新增设备/项目/排序、区分空态文案；
// 向导步骤条已完成步骤显示对勾、核对页参数用中文标签、数据集带样本数。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { renderWorkflow } from "../live/workflows.js";
import { ensureDraft, renderWizard } from "../live/training-wizard.js";

const workspace = { id: "wsp_1", name: "研发组" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "", groups: [],
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true } },
  access: { actions: ["models.write", "datasets.write", "training.read", "training.write", "services.write", "assistants.use"], quota: {}, role: "admin" },
  templates: [] };
const LONG = "a".repeat(200);
const pagination = { total: 2, page: 1, page_size: 20 };

function jobsCtx(overrides = {}) {
  return { ...base, path: "/runs", ...overrides,
    data: { data: [
      { id: "j1", name: "已完成任务", task_type: "text_classification", status: "succeeded", device_kind: "cpu",
        result: { accuracy: 0.9, macro_f1: 0.85, validation_loss: 0.5 }, model_name: "模型A", dataset_name: "数据A", dataset_number: 2,
        created_at: "2026-11-27T00:00:00Z", started_at: "2026-11-27T00:00:00Z", finished_at: "2026-11-27T01:00:00Z" },
      { id: "j2", name: `超长名称任务${LONG}`, task_type: "text_classification", status: "running", device_kind: "cuda",
        result: {}, model_name: "模型B", dataset_name: null, dataset_number: null,
        created_at: "2026-11-27T00:00:00Z", started_at: "2026-11-27T00:00:00Z" },
    ], pagination, projects: [{ id: "p1", name: "真实实验" }], ...(overrides.data || {}) } };
}

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("训练列表：数据集与耗时在行内元数据行，名称超长省略悬停可见", () => {
  const html = check(renderWorkflow(jobsCtx()), "训练列表");
  // 58-3：十二列表格改为行列表，不再有表头列；数据集与耗时进每行的
  // 元数据行（任务类型 · 模型 · 数据集 · 设备 · 创建时间）与右侧耗时。
  assert.ok(html.includes('<ul class="ds-job-rows">') && !html.includes("<th>"), "列表应为行列表、不再用表格");
  assert.ok(html.includes("数据A / v2"), "已完成任务应在元数据行显示数据集名与版本号");
  assert.ok(html.includes("1小时0分"), "已完成任务应显示总耗时");
  assert.ok(html.includes("进行中 "), "运行中任务应显示进行中耗时");
  assert.ok(html.includes(`class="live-source"`) && html.includes(`title="超长名称任务${LONG}"`), "超长名称应省略并悬停查看");
  assert.ok(html.includes('class="job-duration"'), "耗时应用不换行样式");
});

test("训练列表：筛选工具栏含任务类型、状态、设备、项目与排序", () => {
  const html = check(renderWorkflow(jobsCtx()), "训练列表筛选");
  for (const [key, label] of [["task_type", "任务类型"], ["status", "任务状态"], ["device_kind", "设备"], ["project", "训练项目"], ["sort", "排序"]]) {
    assert.ok(html.includes(`data-query-filter="${key}"`), `筛选栏应有 ${label}（${key}）`);
  }
  assert.ok(html.includes('value="p1"') && html.includes("真实实验"), "项目筛选应列出已有项目");
  assert.ok(html.includes("最新在前") && html.includes("最早在前"), "排序应有最新/最早两档");
  const noProjects = check(renderWorkflow(jobsCtx({ data: { projects: [] } })), "无项目训练列表");
  assert.ok(!noProjects.includes('data-query-filter="project"'), "没有项目时不应渲染空的项目筛选");
});

test("训练列表：空态文案按类型区分，带筛选条件时说明无符合项", () => {
  const empty = check(renderWorkflow(jobsCtx({ data: { data: [], pagination: { total: 0, page: 1, page_size: 20 } } })), "空训练列表");
  assert.ok(empty.includes("暂无训练任务") && !empty.includes("暂无记录"), "空列表应用类型专属文案");
  const filtered = check(renderWorkflow(jobsCtx({ params: new URLSearchParams("status=failed"), data: { data: [], pagination: { total: 0, page: 1, page_size: 20 } } })), "筛选后空列表");
  assert.ok(filtered.includes("没有符合筛选条件的任务"), "带筛选条件时应说明无符合项");
  const evaluate = check(renderWorkflow(jobsCtx({ path: "/evaluation", data: { data: [], pagination: { total: 0, page: 1, page_size: 20 } } })), "空评估列表");
  assert.ok(evaluate.includes("暂无评估任务"));
});

test("训练向导：已完成步骤显示对勾，当前步骤仍显示序号", () => {
  const ctx = { workspace, params: new URLSearchParams(), access: { actions: ["training.write", "datasets.write"] },
    data: { options: { models: [{ id: "m1", name: "文本模型", version: "v1", task_type: "text_classification", trainer_id: "text-classifier-v1" }],
      datasets: [{ id: "d1", dataset_id: "data1", name: "文本数据", task_type: "text_classification", number: 1, sample_count: 20 }] },
      projects: [], nodes: [] } };
  const draft = ensureDraft(ctx);
  draft.values.name = "真实任务"; draft.values.dataset_version_id = "d1"; draft.step = 2;
  const html = check(renderWizard(ctx), "训练向导步骤条");
  assert.ok(html.includes("<span>✓</span>"), "已完成步骤应显示对勾而非序号");
  assert.ok(html.includes("<span>3</span>"), "当前步骤应显示序号 3");
  assert.ok(html.includes('aria-current="step"'), "当前步骤应标记 aria-current");
});

test("训练向导核对页：参数用中文标签，数据集带样本数，不再裸露配置键", () => {
  const ctx = { workspace, params: new URLSearchParams(), access: { actions: ["training.write", "datasets.write"] },
    data: { options: { models: [{ id: "m1", name: "文本模型", version: "v1", task_type: "text_classification", trainer_id: "text-classifier-v1" }],
      datasets: [{ id: "d1", dataset_id: "data1", name: "文本数据", task_type: "text_classification", number: 1, sample_count: 20 }] },
      projects: [], nodes: [] } };
  const draft = ensureDraft(ctx);
  draft.values.name = "真实任务"; draft.values.dataset_version_id = "d1"; draft.values.epochs = 10; draft.step = 3;
  const html = check(renderWizard(ctx), "训练向导核对页");
  assert.ok(html.includes("验证比例") && html.includes("Epochs") && html.includes("Batch size"), "核对页参数应用中文/表单同款标签");
  assert.ok(!html.includes("<dt>epochs</dt>") && !html.includes("<dt>validation_ratio</dt>"), "核对页不应裸露配置键");
  assert.ok(html.includes("文本数据 / v1 · 20 条"), "核对页数据集应带版本号与样本数");
});

test("22-5 样式：耗时不换行规则齐全", () => {
  const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "live", "console.css"), "utf8");
  assert.ok(css.includes(".job-duration"), "console.css 应包含耗时不换行规则");
});
