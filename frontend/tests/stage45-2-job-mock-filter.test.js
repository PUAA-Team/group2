// Stage 45-2 作业列表 mock 筛选：筛选栏增加“全部来源/真实/演示”三档，透传到
// 列表请求与空态判定；后端 mock 参数见后端测试。
import test from "node:test";
import assert from "node:assert/strict";
import { loadWorkflow, renderWorkflow } from "../live/workflows.js";

const workspace = { id: "wsp_1", name: "研发组" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "", groups: [],
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true } },
  access: { actions: ["models.write", "datasets.write", "training.read", "training.write", "services.write", "assistants.use"], quota: {}, role: "admin" },
  templates: [] };
const pagination = { total: 1, page: 1, page_size: 20 };

function jobsCtx(overrides = {}) {
  return { ...base, path: "/runs", ...overrides,
    data: { data: [
      { id: "j1", name: "演示训练", task_type: "text_classification", status: "succeeded", device_kind: "cpu",
        result: { mock: true }, model_name: "模型A", dataset_name: "数据A", dataset_number: 2, created_at: "2026-11-27T00:00:00Z" },
    ], pagination, projects: [], ...(overrides.data || {}) } };
}

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("<script>alert"), `${label} 输出未转义的 script`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("筛选栏含全部来源/真实/演示三档，选中值回显", () => {
  const html = check(renderWorkflow(jobsCtx()), "mock 筛选栏");
  assert.ok(html.includes('data-query-filter="mock"'), "应有 mock 筛选下拉");
  assert.ok(html.includes(">全部来源</option>"), "应有全部来源档");
  assert.ok(html.includes(">真实</option>"), "应有真实档");
  assert.ok(html.includes(">演示</option>"), "应有演示档");
  assert.ok(html.includes('<option value="" selected>全部来源</option>'), "未筛选时默认选中全部来源");
  const mockHtml = check(renderWorkflow(jobsCtx({ params: new URLSearchParams("mock=true") })), "mock=true 回显");
  assert.ok(mockHtml.includes('<option value="true" selected>演示</option>'), "mock=true 时应选中演示");
  const realHtml = check(renderWorkflow(jobsCtx({ params: new URLSearchParams("mock=false") })), "mock=false 回显");
  assert.ok(realHtml.includes('<option value="false" selected>真实</option>'), "mock=false 时应选中真实");
});

test("mock 筛选下列表为空时显示无符合条件的空态", () => {
  const params = new URLSearchParams("mock=true");
  const html = check(renderWorkflow(jobsCtx({ params, data: { data: [], pagination: { total: 0, page: 1, page_size: 20 }, projects: [] } })), "mock 筛选空态");
  assert.ok(html.includes("没有符合筛选条件的任务"), "带 mock 筛选的空列表应提示无符合条件");
  const plain = check(renderWorkflow(jobsCtx({ data: { data: [], pagination: { total: 0, page: 1, page_size: 20 }, projects: [] } })), "无筛选空态");
  assert.ok(plain.includes("暂无训练任务"), "无筛选的空列表仍显示按类型区分的空态");
});

test("mock 筛选透传到列表请求", async () => {
  const seen = [];
  const api = { request: async url => { seen.push(url); return { data: [], pagination }; }, all: async () => [] };
  await loadWorkflow(api, { ...base, path: "/runs", params: new URLSearchParams("mock=true"), page: 1, q: "" }, null);
  assert.ok(seen[0].includes("mock=true"), `列表请求应带 mock=true，实际：${seen[0]}`);
  seen.length = 0;
  await loadWorkflow(api, { ...base, path: "/runs", params: new URLSearchParams("mock=false"), page: 1, q: "" }, null);
  assert.ok(seen[0].includes("mock=false"), `列表请求应带 mock=false，实际：${seen[0]}`);
  seen.length = 0;
  await loadWorkflow(api, { ...base, path: "/runs", params: new URLSearchParams(), page: 1, q: "" }, null);
  assert.ok(!seen[0].includes("mock="), `未筛选时列表请求不应带 mock 参数，实际：${seen[0]}`);
});
