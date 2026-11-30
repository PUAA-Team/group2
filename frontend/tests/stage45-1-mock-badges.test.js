// Stage 45-1 作业详情与节点页 mock 徽标：结果含 "mock": true 的作业在
// 执行结果区顶部打“演示数据”徽标；设备型号带 mock 前缀的节点在节点列表
// （设备页与计算节点表）与节点详情里打“演示节点”徽标；设备卡片本身已
// 显示 mock 型号，不再另打设备级徽标。
import test from "node:test";
import assert from "node:assert/strict";
import { renderTrainingDetail } from "../live/job-detail.js";
import { hasMockDevice, isMockNode, renderCompute } from "../live/compute.js";
import { metricChart } from "../live/workflows.js";

const workspace = { id: "wsp_1", name: "研发组", owner_id: "usr_1" };
const session = { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["workspaces.create"] } };
const base = { workspace, workspaces: [workspace], session, params: new URLSearchParams(), page: 1, q: "", groups: [],
  access: { actions: ["models.write", "datasets.write", "members.manage", "training.read", "training.write", "services.write", "assistants.use", "resources.manage"], quota: {}, role: "admin" },
  data: {}, templates: [] };

const mockLabel = '<span class="status-label" aria-hidden="true">演示数据</span>';
const mockNodeLabel = '<span class="status-label" aria-hidden="true">演示节点</span>';
const countLabel = (html, label) => html.split(label).length - 1;

test("作业详情：mock 结果在执行结果区顶部打演示数据徽标，真实结果不打", () => {
  const job = { id: "j1", name: "mock 训练", kind: "train", status: "succeeded", task_type: "text_classification",
    model_version_id: "m1", dataset_version_id: "d1", config: { epochs: 10, batch_size: 32, learning_rate: 0.001 },
    snapshot: {}, result: { accuracy: 0.9, macro_f1: 0.85, validation_loss: 1.2345, mock: true },
    queue_reason: null, error: null, execution: { started_at: "2026-11-29T00:00:00Z", finished_at: "2026-11-29T01:00:00Z" },
    artifact_sha256: "abc", artifact_bytes: 2048, output_model_version_id: "mv1", created_at: "2026-11-29T00:00:00Z" };
  const ctx = { ...base, params: new URLSearchParams("tab=overview"), data: { item: job,
    events: [{ type: "metric", payload: { epoch: 3, loss: 1.2, val_loss: 1.1 } }],
    options: { models: [{ id: "m1", name: "文本模型", version: "v1" }], datasets: [{ id: "d1", name: "文本数据", number: 2 }] } } };
  const html = renderTrainingDetail(ctx, metricChart);
  assert.equal(countLabel(html, mockLabel), 1, "mock 作业的执行结果区应恰有一个演示数据徽标");
  assert.ok(html.indexOf(mockLabel) > html.indexOf("执行结果"), "徽标应在执行结果标题之后、结果区顶部");
  const real = renderTrainingDetail({ ...ctx, data: { ...ctx.data, item: { ...job, result: { accuracy: 0.9, macro_f1: 0.85, validation_loss: 1.2345 } } } }, metricChart);
  assert.ok(!real.includes("演示数据"), "真实作业不应出现演示数据徽标");
});

const mockNode = { id: "nod_mock", name: "mock-演示节点", workspace_id: "wsp_1", status: "在线", slots: 2,
  inventory: { hostname: "mock-host", platform: "Linux", cpu_count: 8, memory_mb: 16000, runtime: { cuda_available: true, torch_version: "2.5" } },
  devices: [{ id: "dev_mock", name: "mock GeForce RTX 4090", kind: "cuda", present: true, memory_mb: 24576, metrics: { utilization: 5, used_memory_mb: 1024 }, status: "空闲" },
    { id: "dev_cpu", name: "Intel Core i7", kind: "cpu", present: true, memory_mb: 16000, metrics: {}, status: "空闲" }] };
const realNode = { id: "nod_1", name: "GPU 开发机", workspace_id: "wsp_1", status: "在线", slots: 2,
  inventory: { hostname: "host", platform: "Windows", cpu_count: 8, memory_mb: 16000, runtime: { cuda_available: true, torch_version: "2.5" } },
  devices: [{ id: "dev_1", name: "RTX 4060", kind: "cuda", present: true, memory_mb: 8188, metrics: { utilization: null }, status: "空闲" }] };
const computeCtx = { path: "/admin/resources", params: new URLSearchParams(), q: "", workspace: { id: "wsp_1" }, workspaces: [{ id: "wsp_1", name: "研发" }],
  session: { user: { is_admin: true }, access: { actions: ["resources.read", "resources.manage"] } }, access: { actions: ["resources.read", "resources.manage"] },
  data: { data: [mockNode, realNode], runtime: { local_enabled: false, runtimes: [] } } };

test("节点列表：mock 节点在设备页与计算节点表都打演示节点徽标，真实节点不打", () => {
  assert.ok(isMockNode(mockNode) && !isMockNode(realNode), "mock 判定：节点名 mock- 前缀或设备型号 mock 前缀都算演示节点");
  assert.ok(isMockNode({ name: "mock-未开开关", devices: [{ name: "RTX 4060" }] }), "节点名 mock- 开头、无 mock 设备时同样算演示节点（52-1 完整后端口径）");
  assert.ok(!isMockNode({ name: "Mock-演示节点", devices: [{ name: "RTX 4060" }] }), "节点名大写 Mock- 开头不算 mock 节点");
  assert.ok(hasMockDevice(mockNode) && !hasMockDevice({ name: "mock-未开开关", devices: [{ name: "RTX 4060" }] }), "hasMockDevice 只认设备型号的 mock 前缀");
  assert.ok(!isMockNode({ devices: [{ name: "Mock RTX 4090" }] }), "大写 Mock 前缀不算 mock 设备");
  assert.ok(!isMockNode({ devices: [{ kind: "cuda" }] }), "缺失型号不算 mock 设备");
  assert.ok(!isMockNode({ devices: [] }), "无设备不算 mock 节点");
  const devicesHtml = renderCompute(computeCtx);
  assert.equal(countLabel(devicesHtml, mockNodeLabel), 1, "设备页 mock 节点应恰有一个演示节点徽标");
  assert.ok(devicesHtml.includes("mock GeForce RTX 4090"), "设备卡片仍直接显示 mock 型号");
  const nodesHtml = renderCompute({ ...computeCtx, params: new URLSearchParams("tab=nodes") });
  assert.equal(countLabel(nodesHtml, mockNodeLabel), 1, "计算节点表 mock 节点应恰有一个演示节点徽标");
  assert.ok(nodesHtml.includes("mock-演示节点") && nodesHtml.includes("GPU 开发机"));
});

test("节点详情：mock 节点详情页打演示节点徽标，真实节点不打", () => {
  const mockHtml = renderCompute({ ...computeCtx, data: { detail: mockNode, history: null } });
  assert.equal(countLabel(mockHtml, mockNodeLabel), 1, "mock 节点详情应恰有一个演示节点徽标");
  assert.ok(mockHtml.includes("mock GeForce RTX 4090"), "详情页设备清单仍显示 mock 型号");
  const realHtml = renderCompute({ ...computeCtx, data: { detail: realNode, history: null } });
  assert.ok(!realHtml.includes("演示节点"), "真实节点详情不应出现演示节点徽标");
});
