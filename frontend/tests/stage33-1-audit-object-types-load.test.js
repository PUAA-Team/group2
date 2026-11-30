// Stage 33-1 管理端审计页接后端下发的对象类型清单（32-3 残留）：
// 26-2 的后端清单此前只在 32-3 已删的死分支里拉取，管理端审计页一直走
// 内置 OBJECT_TYPES 回落；本轮在 loadManagement 里接通：进 /admin/audit
// 时与目录审计列表并行取 GET /api/v1/admin/audit-object-types，结果存入
// ctx.auditObjectTypes 供筛选弹窗的对象类型下拉使用，失败置 null 回落
// 内置清单、不阻塞列表加载；非审计管理页不取该接口并清掉旧值。
import test from "node:test";
import assert from "node:assert/strict";
import { loadManagement } from "../live/administration.js";
import { queryDialog } from "../live/query-controls.js";

const SERVER_TYPES = [{ code: "datasets", label: "数据集" }, { code: "newthing", label: "newthing" }];

function auditCtx(overrides = {}) {
  return {
    path: "/admin/audit", page: 1, q: "", params: new URLSearchParams(),
    auditCursors: ["stale"], workspaces: [], ...overrides,
  };
}

test("进审计页时并行取对象类型清单并存入 ctx，列表请求仍正常返回", async () => {
  const calls = [];
  const api = {
    async request(path) {
      calls.push(path);
      if (path === "/admin/audit-object-types") return { data: SERVER_TYPES };
      return { data: [], pagination: { page: 1, page_size: 20, next_cursor: null, has_more: false } };
    },
  };
  const ctx = auditCtx();
  const result = await loadManagement(api, ctx, undefined);
  assert.deepEqual(result.data, []);
  assert.ok(calls.some(path => path.startsWith("/admin/asset-catalog/audit?")), "应请求目录审计列表");
  assert.ok(calls.includes("/admin/audit-object-types"), "应并行请求对象类型清单");
  assert.deepEqual(ctx.auditObjectTypes, SERVER_TYPES);
  assert.deepEqual(ctx.auditCursors, [], "回到第 1 页仍应清空上一页栈");
});

test("对象类型接口失败时置 null 回落内置清单，列表仍正常返回", async () => {
  const api = {
    async request(path) {
      if (path === "/admin/audit-object-types") throw new Error("接口不可用");
      return { data: [], pagination: {} };
    },
  };
  const ctx = auditCtx();
  const result = await loadManagement(api, ctx, undefined);
  assert.deepEqual(result.data, []);
  assert.equal(ctx.auditObjectTypes, null, "失败时应置 null，由 auditObjectTypes 回落内置清单");
});

test("非审计管理页不取对象类型接口，并清掉上次审计页留下的旧值", async () => {
  const calls = [];
  const api = { async request(path) { calls.push(path); return { data: [] }; } };
  const ctx = auditCtx({ path: "/admin/data", auditObjectTypes: SERVER_TYPES });
  await loadManagement(api, ctx, undefined);
  assert.ok(!calls.includes("/admin/audit-object-types"), "非审计页不应请求对象类型清单");
  assert.equal(ctx.auditObjectTypes, null, "非审计页应清掉旧清单");
});

test("进页后筛选弹窗以后端清单为准渲染对象类型下拉", async () => {
  const api = {
    async request(path) {
      if (path === "/admin/audit-object-types") return { data: SERVER_TYPES };
      return { data: [], pagination: {} };
    },
  };
  const ctx = auditCtx();
  await loadManagement(api, ctx, undefined);
  const fields = queryDialog({ kind: "query-filter", item: { path: "/admin/audit", params: [], object_type: "datasets" } }, ctx).fields;
  assert.ok(fields.includes('value="newthing"') && fields.includes(">newthing</option>"), "后端新增首段应出现在下拉里");
  assert.ok(!fields.includes('value="jobs"'), "以后端清单为准，不再混入内置清单");
});
