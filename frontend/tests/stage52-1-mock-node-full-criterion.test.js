// Stage 52-1 isMockNode 改走完整后端口径（45-1/47-3/51-3 残留）：前端
// compute.js 的 isMockNode 原先只认设备型号 mock 前缀，后端 node_is_mock /
// job_is_mock 还认节点名 mock- 前缀，调度器与统计口径都按完整口径走，节点
// 列表/设备页上名为 mock- 但无 mock 设备的节点不打“演示节点”徽标，与后端
// 判定不一致；本轮把 isMockNode 改为完整口径（节点名 mock- 前缀或任一设备
// 型号 mock 前缀），设备-only 判定抽为 hasMockDevice 供 47-3/48-2 复用——
// 47-3 的错配提示改走“无 mock 设备”判定（否则节点名 mock- 开头时
// isMockNode 恒真、错配提示永不触发），48-2 的混合提示改走 hasMockDevice +
// 真实设备（否则仅名 mock 的节点会被误判为混合节点），51-3 的 isMockNodeId
// 复用 isMockNode、删重复判定。
import test from "node:test";
import assert from "node:assert/strict";
import { hasMockDevice, isMockNode, renderCompute } from "../live/compute.js";
import { isMockNodeId } from "../live/resource-options.js";

const workspace = { id: "wsp_1", name: "研发组", owner_id: "usr_1" };
const session = { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["workspaces.create"] } };
const base = { workspace, workspaces: [workspace], session, params: new URLSearchParams(), page: 1, q: "", groups: [],
  access: { actions: ["models.write", "datasets.write", "members.manage", "training.read", "training.write", "services.write", "assistants.use", "resources.manage"], quota: {}, role: "admin" },
  data: {}, templates: [] };

const realDevices = [{ id: "dev_1", name: "RTX 4060", kind: "cuda", present: true, memory_mb: 8188, metrics: { utilization: null }, status: "空闲" }];
const mockDevices = [{ id: "dev_mock", name: "mock GeForce RTX 4090", kind: "cuda", present: true, memory_mb: 24576, metrics: { utilization: 5, used_memory_mb: 1024 }, status: "空闲" }];
const inventory = { hostname: "host", platform: "Linux", cpu_count: 8, memory_mb: 16000, runtime: { cuda_available: true, torch_version: "2.5" } };
const nameOnlyNode = { id: "nod_nameonly", name: "mock-未开开关", workspace_id: "wsp_1", status: "在线", slots: 2, inventory, devices: realDevices };
const deviceOnlyNode = { id: "nod_deviceonly", name: "GPU 开发机", workspace_id: "wsp_1", status: "在线", slots: 2, inventory, devices: mockDevices };
const realNode = { id: "nod_1", name: "GPU 开发机", workspace_id: "wsp_1", status: "在线", slots: 2, inventory, devices: realDevices };
const computeCtx = { path: "/admin/resources", params: new URLSearchParams(), q: "", workspace: { id: "wsp_1" }, workspaces: [{ id: "wsp_1", name: "研发" }],
  session: { user: { is_admin: true }, access: { actions: ["resources.read", "resources.manage"] } }, access: { actions: ["resources.read", "resources.manage"] },
  data: { data: [nameOnlyNode, deviceOnlyNode, realNode], runtime: { local_enabled: false, runtimes: [] } } };

const mockNodeLabel = '<span class="status-label" aria-hidden="true">演示节点</span>';
const deviceHint = "该节点名以 mock- 开头，但未上报演示设备，可能是误命名或 mock 开关未打开";
const nameHint = "该节点上报了演示设备，但节点名未按约定以 mock- 开头";
const mixedHint = "该节点既有演示设备又有真实设备，可能是 mock 节点误接了真实设备或真实节点开了 mock 开关";
const countLabel = (html, label) => html.split(label).length - 1;

test("节点名 mock- 开头但无 mock 设备时打徽标且仍出错配提示，设备-only 节点同样打徽标且给出命名提示", () => {
  // 口径：节点名与设备型号两路信号都认；hasMockDevice 只认设备一路。
  assert.ok(isMockNode(nameOnlyNode), "节点名 mock- 开头算演示节点");
  assert.ok(isMockNode(deviceOnlyNode), "设备型号 mock 前缀算演示节点");
  assert.ok(!hasMockDevice(nameOnlyNode), "仅名 mock- 开头的节点没有 mock 设备");
  assert.ok(hasMockDevice(deviceOnlyNode), "设备型号 mock 前缀的节点有 mock 设备");
  assert.ok(!isMockNode(realNode) && !hasMockDevice(realNode), "纯真实节点两路判定都为假");
  // 51-3 的 isMockNodeId 复用同一口径，不再自带重复判定。
  const nodes = [nameOnlyNode, deviceOnlyNode, realNode];
  assert.equal(isMockNodeId(nodes, "nod_nameonly"), true, "isMockNodeId 同样认节点名信号");
  assert.equal(isMockNodeId(nodes, "nod_deviceonly"), true, "isMockNodeId 同样认设备型号信号");
  assert.equal(isMockNodeId(nodes, "nod_1"), false, "isMockNodeId 对真实节点为假");
  // 仅名 mock 的节点详情：打徽标 + 错配提示，不出命名提示与混合提示。
  const nameOnlyHtml = renderCompute({ ...computeCtx, data: { detail: nameOnlyNode, history: null } });
  assert.equal(countLabel(nameOnlyHtml, mockNodeLabel), 1, "仅名 mock- 开头的节点详情打演示节点徽标");
  assert.ok(nameOnlyHtml.includes(deviceHint), "仅名 mock- 开头的节点详情仍出现错配提示");
  assert.ok(!nameOnlyHtml.includes(nameHint), "仅名 mock- 开头的节点不应出现未按约定命名的提示");
  assert.ok(!nameOnlyHtml.includes(mixedHint), "仅名 mock- 开头的节点不应出现混合提示");
  // 设备-only 的节点详情：打徽标 + 命名提示，不出错配提示与混合提示。
  const deviceOnlyHtml = renderCompute({ ...computeCtx, data: { detail: deviceOnlyNode, history: null } });
  assert.equal(countLabel(deviceOnlyHtml, mockNodeLabel), 1, "设备-only 的 mock 节点详情打演示节点徽标");
  assert.ok(deviceOnlyHtml.includes(nameHint), "设备-only 的 mock 节点详情出现未按约定命名的提示");
  assert.ok(!deviceOnlyHtml.includes(deviceHint), "设备-only 的 mock 节点不应出现错配提示");
  assert.ok(!deviceOnlyHtml.includes(mixedHint), "设备-only 的 mock 节点（无真实设备）不应出现混合提示");
});

test("纯真实节点不打徽标，列表页上仅名 mock 的节点同样打徽标", () => {
  const realHtml = renderCompute({ ...computeCtx, data: { detail: realNode, history: null } });
  assert.ok(!realHtml.includes("演示节点") && !realHtml.includes(deviceHint) && !realHtml.includes(nameHint) && !realHtml.includes(mixedHint),
    "纯真实节点详情不应出现徽标与三类提示");
  const devicesHtml = renderCompute(computeCtx);
  assert.equal(countLabel(devicesHtml, mockNodeLabel), 2, "设备页仅名 mock 与设备-only 两处节点各打一个演示节点徽标");
  const nodesHtml = renderCompute({ ...computeCtx, params: new URLSearchParams("tab=nodes") });
  assert.equal(countLabel(nodesHtml, mockNodeLabel), 2, "计算节点表仅名 mock 与设备-only 两处节点各打一个演示节点徽标");
});
