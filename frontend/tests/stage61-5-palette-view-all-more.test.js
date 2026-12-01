// Stage 61-5 搜索“查看全部”入口覆盖其余可搜索类别（60-4 残留，核查先行）。
// 核查结论：除作业/数据集/模型/训练项目四类外，符合 60-4 口径（列表接口有 q
// 搜索且返回 pagination.total、列表页读 URL 的 q、有行可跳的详情目标）的只剩
// 三类——计算节点（/resources → /monitor?node=）、数据处理任务
// （/data-operations → /data-operations/{id}）、标注批次（/annotation-batches
// → /annotation/{id}），本轮三路一并补齐；其余类别均不符合口径，见
// docs/stage61-5/实施与验收.md 的核查表，不硬加。
// 每类仍固定取前 5 条，命中总数超过 5 条时组尾追加“查看全部 N 个…”入口。
import test from "node:test";
import assert from "node:assert/strict";
import {
  SEARCH_PAGE_SIZE, commandPaletteDialog, paletteListHtml, searchPaletteItems,
  viewAllEntry, visiblePaletteItems,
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
const opRows = count => Array.from({ length: count }, (_, i) => ({ id: `o${i + 1}`, name: `猫图清洗${i + 1}`, kind: ["clean", "split", "augment"][i % 3] }));
const batchRows = count => Array.from({ length: count }, (_, i) => ({ id: `b${i + 1}`, name: `猫图标注${i + 1}`, dataset_name: "猫图数据集" }));

test("搜索直达：新增三路排在训练项目之后，各行跳转详情、总数超 5 条时组尾追加查看全部入口", async () => {
  const api = stubApi([
    ["/workspaces/ws1/jobs?kind=train", { rows: [], total: 0 }],
    ["/workspaces/ws1/jobs?kind=evaluate", { rows: [], total: 0 }],
    ["/workspaces/ws1/jobs?kind=service", { rows: [], total: 0 }],
    ["/workspaces/ws1/dataset-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/model-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/project-catalog", { rows: rows("p", 1), total: 1 }],
    ["/workspaces/ws1/resources", { rows: rows("n", 5), total: 8 }],
    ["/workspaces/ws1/data-operations", { rows: opRows(5), total: 11 }],
    ["/workspaces/ws1/annotation-batches", { rows: batchRows(5), total: 6 }],
  ]);
  const items = await searchPaletteItems(api, "ws1", "猫图");
  const encoded = encodeURIComponent("猫图");
  assert.deepEqual(items.map(item => [item.group, item.label, item.href]), [
    ["训练项目", "猫图p1", "/projects/p1"],
    ["计算节点", "猫图n1", "/monitor?node=n1"],
    ["计算节点", "猫图n2", "/monitor?node=n2"],
    ["计算节点", "猫图n3", "/monitor?node=n3"],
    ["计算节点", "猫图n4", "/monitor?node=n4"],
    ["计算节点", "猫图n5", "/monitor?node=n5"],
    ["计算节点", "查看全部 8 个计算节点", `/monitor?q=${encoded}`],
    ["数据处理", "猫图清洗1", "/data-operations/o1"],
    ["数据处理", "猫图清洗2", "/data-operations/o2"],
    ["数据处理", "猫图清洗3", "/data-operations/o3"],
    ["数据处理", "猫图清洗4", "/data-operations/o4"],
    ["数据处理", "猫图清洗5", "/data-operations/o5"],
    ["数据处理", "查看全部 11 个数据处理任务", `/data-operations?q=${encoded}`],
    ["标注批次", "猫图标注1", "/annotation/b1"],
    ["标注批次", "猫图标注2", "/annotation/b2"],
    ["标注批次", "猫图标注3", "/annotation/b3"],
    ["标注批次", "猫图标注4", "/annotation/b4"],
    ["标注批次", "猫图标注5", "/annotation/b5"],
    ["标注批次", "查看全部 6 个标注批次", `/annotation?q=${encoded}`],
  ], "新增三路应排在训练项目之后、各自组尾追加查看全部入口；节点行跳转同一列表页的 ?node= 详情");
  assert.deepEqual(items.filter(item => item.group === "数据处理").map(item => item.hint),
    ["数据处理 · 数据清洗", "数据处理 · 数据划分", "数据处理 · 数据增强", "数据处理 · 数据清洗", "数据处理 · 数据划分", undefined],
    "数据处理行右侧应按任务类型区分，查看全部入口无 hint、渲染时显示组名");
  assert.deepEqual(items.filter(item => item.group === "标注批次").map(item => item.hint),
    ["标注批次 · 猫图数据集", "标注批次 · 猫图数据集", "标注批次 · 猫图数据集", "标注批次 · 猫图数据集", "标注批次 · 猫图数据集", undefined],
    "标注批次行右侧应带数据集名，查看全部入口无 hint");
  assert.ok(api.calls.every(path => path.includes("q=%E7%8C%AB%E5%9B%BE") && path.includes(`page_size=${SEARCH_PAGE_SIZE}`)),
    "新增三路同样带编码后的查询词与每页 5 条");
  assert.equal(api.calls.length, 9, "应恰好发 9 路请求");
});

test("搜索直达：新增三路命中总数不超过 5 条时不出现查看全部入口", async () => {
  const api = stubApi([
    ["/workspaces/ws1/jobs?kind=train", { rows: [], total: 0 }],
    ["/workspaces/ws1/jobs?kind=evaluate", { rows: [], total: 0 }],
    ["/workspaces/ws1/jobs?kind=service", { rows: [], total: 0 }],
    ["/workspaces/ws1/dataset-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/model-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/project-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/resources", { rows: rows("n", 2), total: 2 }],
    ["/workspaces/ws1/data-operations", { rows: opRows(5), total: 5 }],
    ["/workspaces/ws1/annotation-batches", { rows: [], total: 0 }],
  ]);
  const items = await searchPaletteItems(api, "ws1", "猫图");
  assert.ok(items.every(item => !item.label.startsWith("查看全部")), "新增三路全部结果已展示时不应追加查看全部入口");
  assert.equal(items.length, 7, "应只返回新增三路的实际行数");
});

test("搜索直达：新增三路接口未返回 pagination.total 时不追加入口、不编造总数", async () => {
  const api = stubApi([
    ["/workspaces/ws1/jobs?kind=train", { rows: [], total: 0 }],
    ["/workspaces/ws1/jobs?kind=evaluate", { rows: [], total: 0 }],
    ["/workspaces/ws1/jobs?kind=service", { rows: [], total: 0 }],
    ["/workspaces/ws1/dataset-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/model-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/project-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/resources", { rows: rows("n", 5) }],
    ["/workspaces/ws1/data-operations", { rows: opRows(5) }],
    ["/workspaces/ws1/annotation-batches", { rows: batchRows(5) }],
  ]);
  const items = await searchPaletteItems(api, "ws1", "猫图");
  assert.ok(items.every(item => !item.label.startsWith("查看全部")), "新增三路无总数时不应追加查看全部入口");
  assert.equal(items.length, 15, "无总数时仍应返回新增三路各 5 行");
  assert.deepEqual(viewAllEntry(8, 5, "计算节点", "计算节点", undefined, "/monitor?q=x"), [
    { label: "查看全部 8 个计算节点", group: "计算节点", hint: undefined, href: "/monitor?q=x", keywords: "计算节点" },
  ], "节点查看全部入口应与 viewAllEntry 口径一致");
});

test("搜索直达：新增三路单路失败静默跳过，其他路结果照常返回", async () => {
  const api = stubApi([
    ["/workspaces/ws1/jobs?kind=train", { rows: [], total: 0 }],
    ["/workspaces/ws1/jobs?kind=evaluate", { rows: [], total: 0 }],
    ["/workspaces/ws1/jobs?kind=service", { rows: [], total: 0 }],
    ["/workspaces/ws1/dataset-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/model-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/project-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/resources", new Error("403")],
    ["/workspaces/ws1/data-operations", { rows: opRows(1), total: 1 }],
    ["/workspaces/ws1/annotation-batches", { rows: batchRows(1), total: 1 }],
  ]);
  const items = await searchPaletteItems(api, "ws1", "猫图");
  assert.deepEqual(items.map(item => [item.group, item.label]), [
    ["数据处理", "猫图清洗1"],
    ["标注批次", "猫图标注1"],
  ], "失败的节点一路应被跳过");
});

test("渲染与键盘口径：新增三路的查看全部入口走同一 command-palette-run 动作，可被 ↑↓/回车选中", async () => {
  const api = stubApi([
    ["/workspaces/ws1/jobs?kind=train", { rows: [], total: 0 }],
    ["/workspaces/ws1/jobs?kind=evaluate", { rows: [], total: 0 }],
    ["/workspaces/ws1/jobs?kind=service", { rows: [], total: 0 }],
    ["/workspaces/ws1/dataset-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/model-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/project-catalog", { rows: [], total: 0 }],
    ["/workspaces/ws1/resources", { rows: rows("n", 1), total: 7 }],
    ["/workspaces/ws1/data-operations", { rows: [], total: 0 }],
    ["/workspaces/ws1/annotation-batches", { rows: batchRows(1), total: 9 }],
  ]);
  const items = await searchPaletteItems(api, "ws1", "猫图");
  const encoded = encodeURIComponent("猫图");
  const visible = visiblePaletteItems(memberCtx, { query: "猫图", searchResults: items });
  assert.deepEqual(visible.map(item => item.label), [
    "猫图n1", "查看全部 7 个计算节点",
    "猫图标注1", "查看全部 9 个标注批次",
  ], "节点与标注批次的查看全部入口应排在各自唯一一行之后");
  const html = paletteListHtml(visible, 1);
  assert.ok(html.includes(`data-action="command-palette-run" data-id="/monitor?q=${encoded}"`), "节点查看全部入口应走同一执行动作并跳转节点列表页");
  assert.ok(html.includes(`data-action="command-palette-run" data-id="/monitor?node=n1"`), "节点行应走同一执行动作并跳转节点详情");
  assert.ok(html.includes(`data-action="command-palette-run" data-id="/annotation?q=${encoded}"`), "标注批次查看全部入口应走同一执行动作并跳转标注列表页");
  assert.ok(html.includes('<div class="command-palette-group">计算节点</div>'), "应有计算节点分组标题");
  assert.ok(html.includes('<div class="command-palette-group">标注批次</div>'), "应有标注批次分组标题");
});

test("弹窗：输入框占位与页脚文案说明可搜七类内容", () => {
  const dialog = commandPaletteDialog({}, memberCtx);
  assert.ok(dialog.fields.includes("输入命令，或作业 / 数据集 / 模型 / 训练项目 / 计算节点 / 数据处理任务 / 标注批次名称…"), "占位文案应说明可搜七类内容");
  assert.ok(dialog.fields.includes("输入名称可搜索作业 / 数据集 / 模型 / 训练项目 / 计算节点 / 数据处理任务 / 标注批次"), "页脚应说明搜索直达七类");
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage61-5", () => {
  assert.equal(ASSET_VERSION, "stage61-5");
});
