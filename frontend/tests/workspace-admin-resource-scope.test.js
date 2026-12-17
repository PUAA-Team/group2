import test from "node:test";
import assert from "node:assert/strict";
import { renderCompute } from "../live/compute.js";

test("空间管理员只看到本空间设备策略入口，不出现平台节点管理操作", () => {
  const html = renderCompute({
    path: "/monitor",
    params: new URLSearchParams({ node: "nod1" }),
    q: "",
    workspace: { id: "ws1" },
    workspaces: [{ id: "ws1", name: "算法一队" }],
    session: { user: { id: "u1", is_admin: false }, access: { actions: ["resources.read"] } },
    access: { actions: ["resources.read", "members.manage"] },
    data: {
      detail: {
        id: "nod1", workspace_id: "ws1", name: "本队机器", status: "在线", enabled: true, slots: 2,
        inventory: { hostname: "h1", platform: "linux", cpu_count: 4, memory_mb: 8192, runtime: { execution_contract_version: 1 } },
        devices: [{ id: "dev1", name: "RTX 4060", hardware_id: "nvidia:0", purpose: "train_eval", memory_mb: 8192, status: "空闲" }],
      },
      history: { device_id: "dev1", points: [] },
    },
  });
  assert.ok(html.includes('data-action="gov-device-policy"'));
  for (const action of ["node-config", "node-probe", "node-toggle", "node-revoke", "gov-review"]) {
    assert.ok(!html.includes(`data-action="${action}"`), action);
  }
});
