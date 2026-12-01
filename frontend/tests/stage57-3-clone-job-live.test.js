import test from "node:test";
import assert from "node:assert/strict";
import { renderManagement } from "../live/administration.js";
import { ASSET_VERSION } from "../live/ui/version.js";
import { renderWorkflow, workflowAction } from "../live/workflows.js";

const workspace = { id: "w1" };
const context = (path, item) => ({ path, workspace, params: new URLSearchParams(),
  access: { actions: ["training.read", "training.write", "services.write"], quota: { concurrent_jobs: 2 } },
  data: { data: [], options: { models: [], datasets: [] }, projects: [], nodes: [], ...(item ? { item } : {}) } });

const running = { id: "j1", name: "运行中作业", kind: "train", status: "running", config: {}, snapshot: {},
  device_kind: "cpu", created_at: "2026-12-01T02:00:00Z", result: {} };
const succeededService = { id: "s1", name: "在线服务", kind: "service", status: "ready", config: {}, snapshot: {},
  device_kind: "cpu", created_at: "2026-12-01T01:00:00Z", result: {} };

test("作业列表行有克隆按钮，无写权限时不显示", () => {
  const html = renderWorkflow(context("/runs"));
  assert.ok(!html.includes("workflow-clone"));
  const ctx = context("/runs");
  ctx.data = { data: [{ ...running, task_type: "text_classification", model_name: "分类", dataset_name: "数据", device_kind: "cpu" }] };
  const listed = renderWorkflow(ctx);
  // 克隆在状态行末尾：任意状态都可一键克隆（重跑只在已结束作业上出现）。
  assert.ok(listed.includes('data-action="workflow-clone" data-id="j1"'));
  assert.ok(!listed.includes('data-action="workflow-retry"'));
  const readOnly = renderWorkflow({ ...ctx, access: { actions: ["training.read"] } });
  assert.ok(!readOnly.includes('data-action="workflow-clone"'));
});

test("训练详情与评估/服务详情均有克隆按钮", () => {
  const train = renderWorkflow(context("/runs/j1", running));
  assert.ok(train.includes('data-action="workflow-clone" data-id="j1"'));
  // 训练详情页同时保留向导复制配置入口（向导里填表）与一键克隆（直接建草稿）。
  assert.ok(train.includes("复制配置") && train.includes("?copy=j1"));
  const service = renderWorkflow(context("/runs/s1", succeededService));
  assert.ok(service.includes('data-action="workflow-clone" data-id="s1"'));
});

test("一键克隆调 clone 接口：训练进编辑页、服务进详情页并提示", async () => {
  const calls = [];
  const api = { async request(path, options) { calls.push([path, options]); return { data: { id: "j2", kind: "train" } }; } };
  let navigated, toasted;
  const helpers = { api, ctx: context("/runs/j1", running), openModal() {}, render() {}, load: async () => {},
    navigate(path) { navigated = path; }, toast(message) { toasted = message; } };
  await workflowAction("workflow-clone", "j1", helpers);
  assert.deepEqual(calls, [["/workspaces/w1/jobs/j1/clone", { method: "POST" }]]);
  assert.equal(navigated, "/train/new?edit=j2");
  assert.equal(toasted, "已创建副本草稿");
  calls.length = 0; navigated = undefined;
  const serviceApi = { async request() { return { data: { id: "s2", kind: "service" } }; } };
  await workflowAction("workflow-clone", "s1", { ...helpers, api: serviceApi, ctx: context("/runs/s1", succeededService) });
  assert.equal(navigated, "/runs/s2");
});

test("管理端作业表运行中与已完成行都有克隆按钮", () => {
  const ctx = { path: "/admin/jobs", params: new URLSearchParams(), workspaces: [],
    data: { data: [
      { id: "j1", name: "运行中", workspace_id: "w1", workspace_name: "空间甲", actor_name: "成员", kind: "train", status: "running", device_kind: "cpu", created_at: "2026-12-01T02:00:00Z" },
      { id: "j2", name: "已完成", workspace_id: "w1", workspace_name: "空间甲", actor_name: "成员", kind: "train", status: "succeeded", device_kind: "cuda", created_at: "2026-12-01T01:00:00Z" },
    ] } };
  const html = renderManagement(ctx);
  assert.ok(html.includes('data-action="admin-job-clone" data-id="w1:j1"'));
  assert.ok(html.includes('data-action="admin-job-clone" data-id="w1:j2"'));
  // 运行中行仍有停止、已完成行仍有重跑，克隆是额外入口。
  assert.ok(html.includes('data-action="admin-job-stop"') && html.includes('data-action="admin-job-retry"'));
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage57-10", () => {
  assert.equal(ASSET_VERSION, "stage57-10");
});
