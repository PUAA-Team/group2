// Stage 57-10 作业列表按停滞筛选（57-7 延伸）：GET /jobs 新增 stalled
// 参数（后端测试覆盖）；前端训练/评估列表筛选栏新增“仅看停滞”开关，
// 勾选写 stalled=true、取消去掉该参数，带筛选时空态显示“没有停滞的作业”；
// 工作台“训练中”计数旁不加停滞入口（本阶段不改总览页）。
import test from "node:test";
import assert from "node:assert/strict";
import { ASSET_VERSION } from "../live/ui/version.js";
import { loadWorkflow, renderWorkflow } from "../live/workflows.js";

const workspace = { id: "wsp_1", name: "研发组" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "", groups: [],
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true } },
  access: { actions: ["models.read", "models.write", "datasets.read", "datasets.write", "training.read", "training.write",
    "services.write", "services.invoke", "assistants.use", "resources.read", "resources.manage"], quota: {}, role: "admin" },
  templates: [] };
const pagination = { total: 0, page: 1, page_size: 20 };

function jobsCtx(overrides = {}) {
  return { ...base, path: "/runs", ...overrides,
    data: { data: [], pagination, projects: [], failureSummary: null, ...(overrides.data || {}) } };
}

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("仅看停滞开关在训练与评估列表出现、服务列表不出现；勾选状态按参数回显", () => {
  const html = check(renderWorkflow(jobsCtx()), "训练列表开关");
  assert.ok(html.includes("仅看停滞"), "训练列表筛选栏应有仅看停滞开关");
  assert.ok(html.includes('data-stalled-filter'), "开关应带 data-stalled-filter 标记");
  assert.ok(!html.includes("data-stalled-filter checked"), "未筛选时开关不应勾选");
  const on = check(renderWorkflow(jobsCtx({ params: new URLSearchParams("stalled=true") })), "勾选回显");
  assert.ok(on.includes("data-stalled-filter checked"), "stalled=true 时开关应勾选");
  const evalHtml = check(renderWorkflow(jobsCtx({ path: "/evaluation" })), "评估列表开关");
  assert.ok(evalHtml.includes("仅看停滞"), "评估列表同样在停滞口径内，应有开关");
  const serviceHtml = check(renderWorkflow(jobsCtx({ path: "/services" })), "服务列表开关");
  assert.ok(!serviceHtml.includes("仅看停滞"), "服务作业不在停滞口径内，不应有开关");
});

test("stalled=true 时空列表显示“没有停滞的作业”", () => {
  const params = new URLSearchParams("stalled=true");
  const html = check(renderWorkflow(jobsCtx({ params })), "停滞筛选空态");
  assert.ok(html.includes("没有停滞的作业"), "带停滞筛选的空列表应提示没有停滞的作业");
  assert.ok(!html.includes("没有符合筛选条件的任务"), "停滞筛选空态不应再用通用文案");
  assert.ok(!html.includes("暂无训练任务"), "带筛选时不应显示无筛选空态");
});

test("stalled=false 时空列表仍显示通用筛选空态", () => {
  const params = new URLSearchParams("stalled=false");
  const html = check(renderWorkflow(jobsCtx({ params })), "非停滞筛选空态");
  assert.ok(html.includes("没有符合筛选条件的任务"), "stalled=false 仍是筛选态，应显示通用空态");
  assert.ok(!html.includes("没有停滞的作业"), "stalled=false 不应提示没有停滞的作业");
});

test("stalled 筛选透传到列表请求", async () => {
  const seen = [];
  const api = { request: async url => { seen.push(url); return { data: [], pagination }; }, all: async () => [] };
  await loadWorkflow(api, { ...base, path: "/runs", params: new URLSearchParams("stalled=true"), page: 1, q: "" }, null);
  assert.ok(seen[0].includes("stalled=true"), `列表请求应带 stalled=true，实际：${seen[0]}`);
  seen.length = 0;
  await loadWorkflow(api, { ...base, path: "/runs", params: new URLSearchParams("stalled=false"), page: 1, q: "" }, null);
  assert.ok(seen[0].includes("stalled=false"), `列表请求应带 stalled=false，实际：${seen[0]}`);
  seen.length = 0;
  await loadWorkflow(api, { ...base, path: "/runs", params: new URLSearchParams(), page: 1, q: "" }, null);
  assert.ok(!seen[0].includes("stalled="), `未筛选时列表请求不应带 stalled 参数，实际：${seen[0]}`);
});

test("开关 change 分发：勾选写 stalled=true，取消去掉该参数", async () => {
  const handlers = {};
  globalThis.document = {
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelector() { return null; },
    createElement() { return {}; },
    getElementById() { return null; },
  };
  globalThis.location = { hash: "#/runs" };
  const navigated = [];
  const { installEvents } = await import("../live/events.js");
  installEvents({
    api: { async request() { return { data: {} }; } },
    ctx: { ui: {}, workspace: { id: "ws1" }, session: { user: { id: "u1" } }, access: { actions: [] }, data: {} },
    load: async () => {}, render: () => {}, persist: () => {},
    navigate: target => navigated.push(target), toast: () => {}, openModal: () => {}, closeModal: () => {},
  });
  const target = checked => ({
    matches: selector => selector === "[data-stalled-filter]",
    checked, dataset: {}, closest: () => null, form: null,
  });
  handlers.change({ target: target(true) });
  assert.equal(navigated.at(-1), "/runs?stalled=true&page=1", "勾选应写 stalled=true 并回到第 1 页");
  handlers.change({ target: target(false) });
  assert.equal(navigated.at(-1), "/runs?page=1", "取消勾选应去掉 stalled 参数并回到第 1 页");
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage57-10", () => {
  assert.equal(ASSET_VERSION, "stage57-10");
});
