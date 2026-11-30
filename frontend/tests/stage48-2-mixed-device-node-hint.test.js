// Stage 48-2 混合设备节点提示（47-3 残留）：节点同时上报 mock 前缀型号设备
// 与真实设备时，节点详情页在“演示节点”徽标旁追加一行提示（点明该节点既有
// 演示设备又有真实设备，可能是 mock 节点误接了真实设备或真实节点开了 mock
// 开关）；只在详情页出现，设备页与计算节点表不加；纯 mock 节点与纯真实节点
// 不提示；设备型号缺失/非字符串时既不算 mock 也不算真实。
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
const mixedNode = { id: "nod_mixed", name: "mock-混合节点", workspace_id: "wsp_1", status: "在线", slots: 2, inventory, devices: [...mockDevices, ...realDevices] };
const mockNode = { ...mixedNode, id: "nod_mock", name: "mock-演示节点", devices: mockDevices };
const realNode = { ...mixedNode, id: "nod_1", name: "GPU 开发机", devices: realDevices };
const computeCtx = { path: "/admin/resources", params: new URLSearchParams(), q: "", workspace: { id: "wsp_1" }, workspaces: [{ id: "wsp_1", name: "研发" }],
  session: { user: { is_admin: true }, access: { actions: ["resources.read", "resources.manage"] } }, access: { actions: ["resources.read", "resources.manage"] },
  data: { data: [mixedNode, mockNode, realNode], runtime: { local_enabled: false, runtimes: [] } } };

const mockNodeLabel = '<span class="status-label" aria-hidden="true">演示节点</span>';
const mixedHint = "该节点既有演示设备又有真实设备，可能是 mock 节点误接了真实设备或真实节点开了 mock 开关";
const countLabel = (html, label) => html.split(label).length - 1;

test("节点详情：既有 mock 设备又有真实设备时给混合提示，纯 mock 节点与纯真实节点不提示", () => {
  const mixedHtml = renderCompute({ ...computeCtx, data: { detail: mixedNode, history: null } });
  assert.equal(countLabel(mixedHtml, mockNodeLabel), 1, "混合节点详情仍打演示节点徽标");
  assert.ok(mixedHtml.includes(mixedHint), "混合节点详情应出现混合设备提示");
  // 型号缺失的设备既不算 mock 也不算真实：只有 mock 设备 + 缺型号设备时不提示。
  const unnamedHtml = renderCompute({ ...computeCtx, data: { detail: { ...mockNode, devices: [...mockDevices, { id: "dev_x", kind: "cuda", present: true, memory_mb: 8188, metrics: {}, status: "空闲" }] }, history: null } });
  assert.ok(!unnamedHtml.includes(mixedHint), "型号缺失的设备不算真实设备，不应出现混合提示");
  const mockHtml = renderCompute({ ...computeCtx, data: { detail: mockNode, history: null } });
  assert.equal(countLabel(mockHtml, mockNodeLabel), 1, "纯 mock 节点详情仍打演示节点徽标");
  assert.ok(!mockHtml.includes(mixedHint), "纯 mock 节点不应出现混合提示");
  const realHtml = renderCompute({ ...computeCtx, data: { detail: realNode, history: null } });
  assert.ok(!realHtml.includes("演示节点") && !realHtml.includes(mixedHint), "纯真实节点不应出现徽标与混合提示");
  // 仅名 mock- 开头、无 mock 设备的节点打徽标但不提示混合（52-1 回归：混合判定
  // 走 hasMockDevice，否则仅名 mock 的节点会被误判为混合节点）。
  const nameOnlyNode = { ...mixedNode, id: "nod_nameonly", name: "mock-未开开关", devices: realDevices };
  const nameOnlyHtml = renderCompute({ ...computeCtx, data: { detail: nameOnlyNode, history: null } });
  assert.equal(countLabel(nameOnlyHtml, mockNodeLabel), 1, "仅名 mock- 开头的节点详情仍打演示节点徽标");
  assert.ok(!nameOnlyHtml.includes(mixedHint), "仅名 mock- 开头、无 mock 设备的节点不应出现混合提示");
  assert.ok(isMockNode(mixedNode), "混合节点仍算 mock 节点");
});

test("混合提示只在详情页出现：列表页不出现，46-5/47-3 的提示不受影响", () => {
  const devicesHtml = renderCompute(computeCtx);
  assert.ok(!devicesHtml.includes(mixedHint), "设备页不应出现混合提示");
  const nodesHtml = renderCompute({ ...computeCtx, params: new URLSearchParams("tab=nodes") });
  assert.ok(!nodesHtml.includes(mixedHint), "计算节点表不应出现混合提示");
  assert.equal(countLabel(devicesHtml, mockNodeLabel), 2, "设备页仍只有混合节点与真 mock 节点各打一个演示节点徽标");
});
