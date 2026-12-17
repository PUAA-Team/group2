import test from "node:test";
import assert from "node:assert/strict";
import { loadCompute, renderCompute } from "../live/compute.js";
import { formatWait, renderResourceDashboard } from "../live/resource-dashboard.js";

const dashboard = {
  period: { days: 7 },
  jobs: {
    total: 8,
    slices: [
      { key: "succeeded", label: "已完成", count: 1 },
      { key: "running", label: "运行中", count: 2 },
      { key: "queued", label: "排队中", count: 2 },
      { key: "failed", label: "失败", count: 1 },
      { key: "stopped", label: "已停止/取消", count: 2 },
    ],
  },
  users: {
    total_users: 6,
    total_jobs: 8,
    slices: [
      { key: "u1", label: "成员甲", count: 3 },
      { key: "u2", label: "成员乙", count: 2 },
      { key: "other", label: "其他", count: 3 },
    ],
  },
  gpu: {
    total: 4, schedulable: 3, occupied: 2, idle: 1, unavailable: 1,
    models: [{ model: "RTX 4070", total: 4, occupied: 2, idle: 1, unavailable: 1 }],
  },
  queue: {
    queued: 2, running: 3, mine: 1,
    jobs: [
      { id: "job1", name: "最早排队任务", waited_seconds: 80760, reason: "等待设备或节点槽位释放" },
      { id: "job2", name: "第二个任务", waited_seconds: 125, reason: "等待执行额度" },
    ],
  },
};

const ctx = {
  path: "/admin/resources", params: new URLSearchParams(), q: "",
  workspace: { id: "ws1" }, workspaces: [{ id: "ws1", name: "默认空间" }],
  session: { user: { is_admin: true }, access: { actions: ["resources.read", "resources.manage"] } },
  access: { actions: ["resources.read", "resources.manage"] }, data: { dashboard },
};

test("资源页默认显示浅色四区总览并保留原页签", () => {
  const html = renderCompute(ctx);
  for (const title of ["作业状态", "用户统计", "加速卡资源", "任务排队"]) assert.ok(html.includes(title), title);
  assert.ok(html.includes("资源运行统计") && html.includes('data-query-filter="days"'));
  assert.ok(html.includes('class="tab active" href="#/admin/resources?tab=overview"'));
  for (const tab of ["devices", "nodes", "connect"]) assert.ok(html.includes(`tab=${tab}`), tab);
  assert.ok(html.includes('class="resource-donut"') && html.includes('class="resource-gpu-bar"'));
  assert.ok(html.includes("2 / 4") && html.includes("已占用 2") && html.includes("不可用 1"));
  assert.ok(html.includes("22小时26分钟") && html.includes("等待设备或节点槽位释放"));
});

test("空间资源监控使用本空间总览接口并隐藏平台接入页签", async () => {
  const calls = [];
  const viewer = {
    ...ctx, path: "/monitor", params: new URLSearchParams("days=30"),
    session: { user: { is_admin: false }, access: { actions: ["resources.read"] } },
    access: { actions: ["resources.read"] },
  };
  const data = await loadCompute({ async request(path) { calls.push(path); return { data: dashboard }; } }, viewer);
  assert.deepEqual(calls, ["/workspaces/ws1/resources/overview?days=30"]);
  const html = renderCompute({ ...viewer, data });
  assert.ok(html.includes("资源运行统计") && html.includes('<option value="30" selected>'));
  assert.ok(!html.includes("接入新节点"));
});

test("管理员可按近 1 天或 30 天加载总览，等待时间使用紧凑格式", async () => {
  const calls = [];
  const data = await loadCompute({ async request(path) { calls.push(path); return { data: dashboard }; } },
    { ...ctx, params: new URLSearchParams("days=1") });
  assert.deepEqual(calls, ["/admin/resources/overview?days=1"]);
  assert.equal(data.dashboard, dashboard);
  assert.equal(formatWait(42), "42秒");
  assert.equal(formatWait(90060), "1天1小时");
  assert.match(renderResourceDashboard({ ...ctx, data: {} }), /暂无资源统计/);
});

test("空看板保留零状态且不生成 NaN 或虚构设备", () => {
  const empty = {
    jobs: { total: 0, slices: dashboard.jobs.slices.map(item => ({ ...item, count: 0 })) },
    users: { total_users: 0, total_jobs: 0, slices: [] },
    gpu: { total: 0, schedulable: 0, occupied: 0, idle: 0, unavailable: 0, models: [] },
    queue: { queued: 0, running: 0, mine: 0, jobs: [] },
  };
  const html = renderResourceDashboard({ ...ctx, data: { dashboard: empty } });
  assert.ok(html.includes("暂无真实加速卡") && html.includes("暂无排队任务"));
  assert.ok(!html.includes("NaN") && !html.includes("undefined"));
});
