// Stage 60-4 命令面板搜索结果“查看全部”入口（57-6/57-8 残留）。
// 每类搜索结果仍固定取前 5 条，命中总数超过 5 条时组尾追加一条
// “查看全部 N 个…”入口，回车/点击跳转到对应列表页并带上 q 搜索词；
// 总数取列表接口返回的 pagination.total，未返回时不追加（不编造）。
// 作业三路分属三个列表页（/runs、/evaluation、/services），总数与入口按 kind 各自计。
import test from "node:test";
import assert from "node:assert/strict";
import {
  SEARCH_PAGE_SIZE, paletteListHtml, searchPaletteItems, viewAllEntry, visiblePaletteItems,
} from "../live/command-palette.js";
import { ASSET_VERSION } from "../live/ui/version.js";

const memberCtx = { session: { user: { id: "u1", display_name: "成员", is_admin: false } }, access: { actions: [] } };

// 桩 ApiClient：每路返回 { data, pagination: { total } }；total 为 undefined 时只返回 { data }。
function stubApi(routes) {
  const calls = [];
  return {
    calls,
    async request(path, { signal } = {}) {
      calls.push(path);
      if (signal?.aborted) throw Object.assign(new Error("aborted"), { name: "AbortError" });
      for (const [prefix, reply] of routes) {
        if (path.startsWith(prefix)) {
          if (reply instanceof Error) throw reply;
          const { rows, total } = reply;
          return total === undefined ? { data: rows } : { data: rows, pagination: { page: 1, page_size: SEARCH_PAGE_SIZE, total } };
        }
      }
      throw new Error(`未预期的请求：${path}`);
    },
  };
}

const rows = (prefix, count) => Array.from({ length: count }, (_, i) => ({ id: `${prefix}${i + 1}`, name: `猫图${prefix}${i + 1}` }));

test("搜索直达：命中总数超过 5 条时每类组尾追加查看全部入口，指向对应列表页并带 q", async () => {
  const api = stubApi([
    ["/workspaces/ws1/jobs?kind=train", { rows: rows("j", 5), total: 8 }],
    ["/workspaces/ws1/jobs?kind=evaluate", { rows: rows("e", 2), total: 2 }],
    ["/workspaces/ws1/jobs?kind=service", { rows: [], total: 0 }],
    ["/workspaces/ws1/dataset-catalog", { rows: rows("d", 5), total: 12 }],
    ["/workspaces/ws1/model-catalog", { rows: rows("m", 5), total: 7 }],
    ["/workspaces/ws1/project-catalog", { rows: rows("p", 5), total: 6 }],
    ["/workspaces/ws1/resources", { rows: [], total: 0 }],
    ["/workspaces/ws1/data-operations", { rows: [], total: 0 }],
    ["/workspaces/ws1/annotation-batches", { rows: [], total: 0 }],
  ]);
  const items = await searchPaletteItems(api, "ws1", "猫图");
  const encoded = encodeURIComponent("猫图");
  assert.deepEqual(items.map(item => [item.group, item.label, item.href]), [
    ["作业", "猫图j1", "/runs/j1"],
    ["作业", "猫图j2", "/runs/j2"],
    ["作业", "猫图j3", "/runs/j3"],
    ["作业", "猫图j4", "/runs/j4"],
    ["作业", "猫图j5", "/runs/j5"],
    ["作业", "查看全部 8 个训练作业", `/runs?q=${encoded}`],
    ["作业", "猫图e1", "/runs/e1"],
    ["作业", "猫图e2", "/runs/e2"],
    ["数据集", "猫图d1", "/datasets/d1"],
    ["数据集", "猫图d2", "/datasets/d2"],
    ["数据集", "猫图d3", "/datasets/d3"],
    ["数据集", "猫图d4", "/datasets/d4"],
    ["数据集", "猫图d5", "/datasets/d5"],
    ["数据集", "查看全部 12 个数据集", `/datasets?q=${encoded}`],
    ["模型", "猫图m1", "/models/m1"],
    ["模型", "猫图m2", "/models/m2"],
    ["模型", "猫图m3", "/models/m3"],
    ["模型", "猫图m4", "/models/m4"],
    ["模型", "猫图m5", "/models/m5"],
    ["模型", "查看全部 7 个模型", `/models?q=${encoded}`],
    ["训练项目", "猫图p1", "/projects/p1"],
    ["训练项目", "猫图p2", "/projects/p2"],
    ["训练项目", "猫图p3", "/projects/p3"],
    ["训练项目", "猫图p4", "/projects/p4"],
    ["训练项目", "猫图p5", "/projects/p5"],
    ["训练项目", "查看全部 6 个训练项目", `/projects?q=${encoded}`],
  ], "查看全部入口应在各自组尾、总数与列表页 href 应与 kind/类别对应；评估与服务总数不超 5 条时不追加");
  assert.equal(api.calls.length, 9, "应恰好发 9 路请求");
});

test("搜索直达：命中总数不超过 5 条时不出现查看全部入口", async () => {
  const api = stubApi([
    ["/workspaces/ws1/jobs?kind=train", { rows: rows("j", 3), total: 3 }],
    ["/workspaces/ws1/jobs?kind=evaluate", { rows: [], total: 0 }],
    ["/workspaces/ws1/jobs?kind=service", { rows: rows("s", 1), total: 1 }],
    ["/workspaces/ws1/dataset-catalog", { rows: rows("d", 5), total: 5 }],
    ["/workspaces/ws1/model-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/project-catalog", { rows: rows("p", 1), total: 1 }],
    ["/workspaces/ws1/resources", { rows: [], total: 0 }],
    ["/workspaces/ws1/data-operations", { rows: [], total: 0 }],
    ["/workspaces/ws1/annotation-batches", { rows: [], total: 0 }],
  ]);
  const items = await searchPaletteItems(api, "ws1", "猫图");
  assert.ok(items.every(item => !item.label.startsWith("查看全部")), "全部结果已展示时不应追加查看全部入口");
  assert.equal(items.length, 10, "应只返回各路实际行数");
});

test("搜索直达：接口未返回 pagination.total 时不追加入口、不编造总数", async () => {
  const api = stubApi([
    ["/workspaces/ws1/jobs?kind=train", { rows: rows("j", 5) }],
    ["/workspaces/ws1/jobs?kind=evaluate", { rows: [] }],
    ["/workspaces/ws1/jobs?kind=service", { rows: [] }],
    ["/workspaces/ws1/dataset-catalog", { rows: rows("d", 5) }],
    ["/workspaces/ws1/model-catalog", { rows: [] }],
    ["/workspaces/ws1/project-catalog", { rows: [] }],
    ["/workspaces/ws1/resources", { rows: [] }],
    ["/workspaces/ws1/data-operations", { rows: [] }],
    ["/workspaces/ws1/annotation-batches", { rows: [] }],
  ]);
  const items = await searchPaletteItems(api, "ws1", "猫图");
  assert.ok(items.every(item => !item.label.startsWith("查看全部")), "无总数时不应追加查看全部入口");
  assert.deepEqual(viewAllEntry(undefined, 5, "数据集", "数据集", undefined, "/datasets?q=x"), [], "总数未知时返回空数组");
  assert.deepEqual(viewAllEntry(5, 5, "数据集", "数据集", undefined, "/datasets?q=x"), [], "总数等于已取条数时返回空数组");
  assert.deepEqual(viewAllEntry(6, 5, "数据集", "数据集", undefined, "/datasets?q=x"), [
    { label: "查看全部 6 个数据集", group: "数据集", hint: undefined, href: "/datasets?q=x", keywords: "数据集" },
  ], "总数超过已取条数时返回一条入口");
});

test("渲染与键盘口径：查看全部入口走同一 command-palette-run 动作，可被 ↑↓/回车选中", async () => {
  const api = stubApi([
    ["/workspaces/ws1/jobs?kind=train", { rows: [], total: 0 }],
    ["/workspaces/ws1/jobs?kind=evaluate", { rows: [], total: 0 }],
    ["/workspaces/ws1/jobs?kind=service", { rows: rows("s", 1), total: 9 }],
    ["/workspaces/ws1/dataset-catalog", { rows: rows("d", 5), total: 12 }],
    ["/workspaces/ws1/model-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/project-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/resources", { rows: [], total: 0 }],
    ["/workspaces/ws1/data-operations", { rows: [], total: 0 }],
    ["/workspaces/ws1/annotation-batches", { rows: [], total: 0 }],
  ]);
  const items = await searchPaletteItems(api, "ws1", "猫图");
  const encoded = encodeURIComponent("猫图");
  const visible = visiblePaletteItems(memberCtx, { query: "猫图", searchResults: items });
  assert.deepEqual(visible.map(item => item.label), [
    "猫图s1", "查看全部 9 个在线服务",
    "猫图d1", "猫图d2", "猫图d3", "猫图d4", "猫图d5", "查看全部 12 个数据集",
  ], "服务作业的查看全部入口应排在其唯一一行之后、数据集入口排在数据集组尾");
  const html = paletteListHtml(visible, 1);
  assert.ok(html.includes(`data-action="command-palette-run" data-id="/services?q=${encoded}"`), "服务查看全部入口应走同一执行动作并跳转服务列表页");
  assert.ok(html.includes(`data-action="command-palette-run" data-id="/datasets?q=${encoded}"`), "数据集查看全部入口应走同一执行动作并跳转数据集列表页");
  assert.ok(html.includes("查看全部 9 个在线服务"), "列表渲染应含服务查看全部文案");
  assert.equal(ASSET_VERSION, "stage61-5");
});
