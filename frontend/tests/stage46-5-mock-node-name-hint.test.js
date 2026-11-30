// Stage 46-5 mock 节点未按约定命名时节点页提示（42-5 残留）：节点上报 mock
// 设备、但节点名不以 mock- 开头时，节点详情页在“演示节点”徽标旁给一行提示；
// 后端不强制改名、不拦截注册，只作展示提示；节点名以 mock- 开头或为真实节点
// 时不提示；提示只在详情页出现，列表页不出现。
import test from "node:test";
import assert from "node:assert/strict";
import { isMockNode, renderCompute } from "../live/compute.js";

const workspace = { id: "wsp_1", name: "研发组", owner_id: "usr_1" };
const session = { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["workspaces.create"] } };
const base = { workspace, workspaces: [workspace], session, params: new URLSearchParams(), page: 1, q: "", groups: [],
  access: { actions: ["models.write", "datasets.write", "members.manage", "training.read", "training.write", "services.write", "assistants.use", "resources.manage"], quota: {}, role: "admin" },
  data: {}, templates: [] };

const mockDevices = [{ id: "dev_mock", name: "mock GeForce RTX 4090", kind: "cuda", present: true, memory_mb: 24576, metrics: { utilization: 5, used_memory_mb: 1024 }, status: "空闲" }];
const inventory = { hostname: "mock-host", platform: "Linux", cpu_count: 8, memory_mb: 16000, runtime: { cuda_available: true, torch_version: "2.5" } };
const misnamedNode = { id: "nod_mock", name: "GPU 开发机", workspace_id: "wsp_1", status: "在线", slots: 2, inventory, devices: mockDevices };
const namedNode = { ...misnamedNode, id: "nod_mock2", name: "mock-演示节点" };
const realNode = { id: "nod_1", name: "GPU 开发机", workspace_id: "wsp_1", status: "在线", slots: 2,
  inventory: { hostname: "host", platform: "Windows", cpu_count: 8, memory_mb: 16000, runtime: { cuda_available: true, torch_version: "2.5" } },
  devices: [{ id: "dev_1", name: "RTX 4060", kind: "cuda", present: true, memory_mb: 8188, metrics: { utilization: null }, status: "空闲" }] };
const computeCtx = { path: "/admin/resources", params: new URLSearchParams(), q: "", workspace: { id: "wsp_1" }, workspaces: [{ id: "wsp_1", name: "研发" }],
  session: { user: { is_admin: true }, access: { actions: ["resources.read", "resources.manage"] } }, access: { actions: ["resources.read", "resources.manage"] },
  data: { data: [misnamedNode, namedNode, realNode], runtime: { local_enabled: false, runtimes: [] } } };

const mockNodeLabel = '<span class="status-label" aria-hidden="true">演示节点</span>';
const nameHint = "该节点上报了演示设备，但节点名未按约定以 mock- 开头";
const countLabel = (html, label) => html.split(label).length - 1;

test("节点详情：mock 设备但节点名不以 mock- 开头时徽标旁给提示，按约定命名时只打徽标不提示", () => {
  const misnamedHtml = renderCompute({ ...computeCtx, data: { detail: misnamedNode, history: null } });
  assert.equal(countLabel(misnamedHtml, mockNodeLabel), 1, "未按约定命名的 mock 节点详情仍打演示节点徽标");
  assert.ok(misnamedHtml.includes(nameHint), "徽标旁应出现未按约定命名的提示");
  assert.ok(misnamedHtml.indexOf(nameHint) > misnamedHtml.indexOf(mockNodeLabel), "提示应在演示节点徽标之后");
  const namedHtml = renderCompute({ ...computeCtx, data: { detail: namedNode, history: null } });
  assert.equal(countLabel(namedHtml, mockNodeLabel), 1, "按约定命名的 mock 节点详情仍打演示节点徽标");
  assert.ok(!namedHtml.includes(nameHint), "节点名以 mock- 开头时不应出现提示");
  // 节点名缺失时同样提示（一定不符合 mock- 开头约定），且不崩溃。
  const unnamedHtml = renderCompute({ ...computeCtx, data: { detail: { ...misnamedNode, name: undefined }, history: null } });
  assert.ok(unnamedHtml.includes(nameHint), "节点名缺失的 mock 节点详情也应提示");
});

test("提示只在详情页出现：列表页不出现，真实节点详情无徽标无提示", () => {
  const devicesHtml = renderCompute(computeCtx);
  assert.equal(countLabel(devicesHtml, mockNodeLabel), 2, "设备页两处 mock 节点仍各打一个演示节点徽标");
  assert.ok(!devicesHtml.includes(nameHint), "设备页不应出现未按约定命名的提示");
  const nodesHtml = renderCompute({ ...computeCtx, params: new URLSearchParams("tab=nodes") });
  assert.equal(countLabel(nodesHtml, mockNodeLabel), 2, "计算节点表两处 mock 节点仍各打一个演示节点徽标");
  assert.ok(!nodesHtml.includes(nameHint), "计算节点表不应出现未按约定命名的提示");
  const realHtml = renderCompute({ ...computeCtx, data: { detail: realNode, history: null } });
  assert.ok(!realHtml.includes("演示节点") && !realHtml.includes(nameHint), "真实节点详情不应出现徽标与提示");
  assert.ok(!isMockNode(realNode), "真实节点不算 mock 节点");
});
