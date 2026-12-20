import test from "node:test";
import assert from "node:assert/strict";
import { renderSpace } from "../live/pages/overview.js";
import { queryDialog } from "../live/query-controls.js";

test("空间用量账单展示 GPU/CPU 预留、存储、Token 与时间筛选", () => {
  const ctx = {
    workspace: { id: "ws1", name: "算法一队", owner_id: "u1", revision: 1 },
    workspaces: [{ id: "ws1", name: "算法一队" }],
    params: new URLSearchParams({ tab: "manage", created_from: "2026-12-15", created_to: "2026-12-15" }),
    session: { user: { id: "u1", display_name: "张队", is_admin: false }, access: { actions: ["workspaces.create"] } },
    access: { actions: ["members.manage", "training.read"], quota: { gpu_count: 2, concurrent_jobs: 4, storage_gib: 50 } },
    data: {
      members: { data: [{ user_id: "u1", account: "zhang", display_name: "张队", role: "admin", quota: null }] },
      governanceSummary: {
        period: { created_from: "2026-12-15", created_to: "2026-12-15", timezone: "Asia/Shanghai" },
        budget: { concurrent_jobs: 4, gpu_count: 2, storage_gib: 100, usage: { concurrent_jobs: 1, gpu_count: 0, storage_bytes: 1048576 } },
        usage: { gpu_seconds: 7200, cpu_seconds: 1800, assistant_tokens: 120, storage_bytes: 1048576 },
        members: [{
          user_id: "u1", account: "zhang", display_name: "张队", role: "admin", quota: null,
          storage_bytes: 1048576, jobs: { total: 3, active: 1, succeeded: 2, failed: 0 },
          gpu_seconds: 7200, gpu_active_seconds: 3600, cpu_seconds: 1800, assistant_tokens: 120,
        }],
      },
    },
  };
  const html = renderSpace(ctx);
  assert.ok(html.includes("空间预算与成员账单"));
  assert.ok(html.includes("本期 GPU 预留") && html.includes("2.00 小时"));
  assert.ok(html.includes("本期 CPU 预留") && html.includes("0.50 小时"));
  assert.ok(html.includes("GPU 预留时长") && html.includes("运行中 1.00 小时"));
  assert.ok(html.includes("CPU 预留时长"));
  assert.ok(html.includes("开始日期：2026-12-15") && html.includes("结束日期：2026-12-15"));

  const dialog = queryDialog({ kind: "query-filter", item: { path: "/space", created_from: "2026-12-15", created_to: "2026-12-15" } });
  assert.match(dialog.fields, /name="created_from"/);
  assert.match(dialog.fields, /name="created_to"/);
  assert.ok(!dialog.fields.includes('name="creator"') && !dialog.fields.includes('name="action"'));
});
