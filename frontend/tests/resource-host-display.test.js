import test from "node:test";
import assert from "node:assert/strict";
import { renderCompute } from "../live/compute.js";

const inventory = {
  hostname: "worker-a", platform: "Linux", cpu_count: 2, memory_mb: 2048,
  host_id: "host-shared-001", isolation: "container", metrics_source: "cgroup",
  host_cpu_count: 16, host_memory_mb: 65536,
  runtime: { execution_contract_version: 1, torch_version: "2.5", cuda_available: true },
};
const node = {
  id: "nod1", workspace_id: "ws1", name: "容器节点", status: "在线", enabled: true, slots: 1,
  last_seen_at: "2026-12-16T08:00:00Z", last_inventory_at: "2026-12-16T08:00:00Z", inventory,
  devices: [{ id: "dev1", name: "CPU", hardware_id: "cpu:host", kind: "cpu", purpose: "train_eval", memory_mb: 2048, status: "空闲", present: true, metrics: { utilization: 12 } }],
};
const ctx = {
  path: "/monitor", params: new URLSearchParams({ node: "nod1" }), q: "",
  workspace: { id: "ws1" }, workspaces: [{ id: "ws1", name: "算法一队" }],
  session: { user: { id: "u1", is_admin: false }, access: { actions: ["resources.read"] } },
  access: { actions: ["resources.read", "members.manage"] },
  data: { detail: node, history: { device_id: "dev1", points: [] } },
};

test("节点详情展示宿主标识、运行方式与 cgroup 指标来源", () => {
  const html = renderCompute(ctx);
  assert.ok(html.includes("宿主标识") && html.includes("host-shared-001"));
  assert.ok(html.includes("运行方式") && html.includes("容器"));
  assert.ok(html.includes("指标来源") && html.includes("cgroup 指标"));
  assert.ok(html.includes("宿主 CPU 线程") && html.includes("16"));
  assert.ok(html.includes("宿主内存") && html.includes("65536 MiB"));
});

test("设备列表标明 cgroup 来源并按宿主标识显示节点", () => {
  const list = renderCompute({ ...ctx, params: new URLSearchParams("tab=devices"), data: { data: [node] } });
  assert.ok(list.includes("宿主 host-shared-001"));
  assert.ok(list.includes("来源") && list.includes("cgroup 指标"));
});
