// Stage 47-3 节点名 mock- 开头但设备为真实 GPU 的错配提示（46-5 残留）：节点名
// 以 mock- 开头、但设备清单里没有任何 mock 前缀型号设备时，节点详情页在
// `.live-detail-meta` 行追加一行提示；与 46-5 的 mockNameHint 对称（一个是
// “有 mock 设备、无 mock 名”，一个是“有 mock 名、无 mock 设备”）；后端不
// 强制改名、不拦截注册，只作展示提示；真 mock 节点与真实节点不提示；提示
// 只在详情页出现，列表页不出现。
import test from "node:test";
import assert from "node:assert/strict";
import { isMockNode, renderCompute } from "../live/compute.js";

const workspace = { id: "wsp_1", name: "研发组", owner_id: "usr_1" };
const session = { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["workspaces.create"] } };
const base = { workspace, workspaces: [workspace], session, params: new URLSearchParams(), page: 1, q: "", groups: [],
  access: { actions: ["models.write", "datasets.write", "members.manage", "training.read", "training.write", "services.write", "assistants.use", "resources.manage"], quota: {}, role: "admin" },
  data: {}, templates: [] };

const realDevices = [{ id: "dev_1", name: "RTX 4060", kind: "cuda", present: true, memory_mb: 8188, metrics: { utilization: null }, status: "空闲" }];
const mockDevices = [{ id: "dev_mock", name: "mock GeForce RTX 4090", kind: "cuda", present: true, memory_mb: 24576, metrics: { utilization: 5, used_memory_mb: 1024 }, status: "空闲" }];
const inventory = { hostname: "host", platform: "Linux", cpu_count: 8, memory_mb: 16000, runtime: { cuda_available: true, torch_version: "2.5" } };
const mismatchedNode = { id: "nod_mismatch", name: "mock-演示节点", workspace_id: "wsp_1", status: "在线", slots: 2, inventory, devices: realDevices };
const mockNode = { ...mismatchedNode, id: "nod_mock", devices: mockDevices };
const realNode = { ...mismatchedNode, id: "nod_1", name: "GPU 开发机" };
const computeCtx = { path: "/admin/resources", params: new URLSearchParams(), q: "", workspace: { id: "wsp_1" }, workspaces: [{ id: "wsp_1", name: "研发" }],
  session: { user: { is_admin: true }, access: { actions: ["resources.read", "resources.manage"] } }, access: { actions: ["resources.read", "resources.manage"] },
  data: { data: [mismatchedNode, mockNode, realNode], runtime: { local_enabled: false, runtimes: [] } } };

const mockNodeLabel = '<span class="status-label" aria-hidden="true">演示节点</span>';
const deviceHint = "该节点名以 mock- 开头，但未上报演示设备，可能是误命名或 mock 开关未打开";
const countLabel = (html, label) => html.split(label).length - 1;

test("节点详情：节点名 mock- 开头但设备为真实 GPU 时给错配提示，真 mock 节点与真实节点不提示", () => {
  const mismatchedHtml = renderCompute({ ...computeCtx, data: { detail: mismatchedNode, history: null } });
  assert.equal(countLabel(mismatchedHtml, mockNodeLabel), 1, "错配节点详情打演示节点徽标（节点名 mock- 开头即算演示节点，52-1 完整后端口径）");
  assert.ok(mismatchedHtml.includes(deviceHint), "错配节点详情应出现设备错配提示");
  // 设备清单缺失/为空时同样提示（一定没有 mock 前缀型号设备），且不崩溃。
  const noDevicesHtml = renderCompute({ ...computeCtx, data: { detail: { ...mismatchedNode, devices: [] }, history: null } });
  assert.ok(noDevicesHtml.includes(deviceHint), "设备清单为空的 mock- 命名节点详情也应提示");
  const mockHtml = renderCompute({ ...computeCtx, data: { detail: mockNode, history: null } });
  assert.equal(countLabel(mockHtml, mockNodeLabel), 1, "真 mock 节点详情仍打演示节点徽标");
  assert.ok(!mockHtml.includes(deviceHint), "真 mock 节点（名与设备一致）不应出现错配提示");
  const realHtml = renderCompute({ ...computeCtx, data: { detail: realNode, history: null } });
  assert.ok(!realHtml.includes("演示节点") && !realHtml.includes(deviceHint), "真实节点详情不应出现徽标与错配提示");
  assert.ok(isMockNode(mismatchedNode), "错配节点按节点名算 mock 节点（52-1 完整后端口径）");
});

test("错配提示只在详情页出现：列表页不出现，46-5 的未按约定命名提示不受影响", () => {
  const devicesHtml = renderCompute(computeCtx);
  assert.ok(!devicesHtml.includes(deviceHint), "设备页不应出现错配提示");
  const nodesHtml = renderCompute({ ...computeCtx, params: new URLSearchParams("tab=nodes") });
  assert.ok(!nodesHtml.includes(deviceHint), "计算节点表不应出现错配提示");
  assert.equal(countLabel(devicesHtml, mockNodeLabel), 2, "设备页错配节点与真 mock 节点各打一个演示节点徽标");
});
