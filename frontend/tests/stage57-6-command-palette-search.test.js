// Stage 57-6 命令面板扩展：按作业/数据集/模型名搜索直达（57 方向第六个新功能）。
// 复用已有列表接口的 q 搜索（GET /jobs 三种 kind、/dataset-catalog、
// /model-catalog），不新增接口、不改后端；每类最多 5 条，单路失败不影响其他路。
import test from "node:test";
import assert from "node:assert/strict";
import {
  SEARCH_MIN_LENGTH, SEARCH_PAGE_SIZE, commandPaletteDialog, paletteCommands, paletteListHtml,
  searchPaletteItems, visiblePaletteItems,
} from "../live/command-palette.js";
import { ASSET_VERSION } from "../live/ui/version.js";

const memberCtx = { session: { user: { id: "u1", display_name: "成员", is_admin: false } }, access: { actions: [] } };

// 桩 ApiClient：按路径返回固定数据，记录调用次数与查询词。
function stubApi(routes) {
  const calls = [];
  return {
    calls,
    async request(path, { signal } = {}) {
      calls.push(path);
      if (signal?.aborted) throw Object.assign(new Error("aborted"), { name: "AbortError" });
      for (const [prefix, data] of routes) {
        if (path.startsWith(prefix)) {
          if (data instanceof Error) throw data;
          return { data };
        }
      }
      throw new Error(`未预期的请求：${path}`);
    },
  };
}

test("搜索直达：三类作业 + 数据集 + 模型 + 训练项目各取 5 条，按组排序、跳转地址正确", async () => {
  const api = stubApi([
    ["/workspaces/ws1/jobs?kind=train", [{ id: "j1", name: "猫图分类" }, { id: "j2", name: "猫狗二分类" }]],
    ["/workspaces/ws1/jobs?kind=evaluate", [{ id: "j3", name: "猫图评估" }]],
    ["/workspaces/ws1/jobs?kind=service", []],
    ["/workspaces/ws1/dataset-catalog", [{ id: "d1", name: "猫图数据集" }]],
    ["/workspaces/ws1/model-catalog", [{ id: "m1", name: "猫图模型" }, { id: "m2", name: "犬类模型" }]],
    ["/workspaces/ws1/project-catalog", [{ id: "p1", name: "猫图项目" }]],
    ["/workspaces/ws1/resources", []],
    ["/workspaces/ws1/data-operations", []],
    ["/workspaces/ws1/annotation-batches", []],
  ]);
  const items = await searchPaletteItems(api, "ws1", "猫图");
  assert.deepEqual(items.map(item => [item.group, item.label, item.href]), [
    ["作业", "猫图分类", "/runs/j1"],
    ["作业", "猫狗二分类", "/runs/j2"],
    ["作业", "猫图评估", "/runs/j3"],
    ["数据集", "猫图数据集", "/datasets/d1"],
    ["模型", "猫图模型", "/models/m1"],
    ["模型", "犬类模型", "/models/m2"],
    ["训练项目", "猫图项目", "/projects/p1"],
  ], "三类作业在前、数据集次之、模型其后、训练项目在后（61-5 起其后还有计算节点/数据处理/标注批次三组，本桩三路均为空）");
  assert.deepEqual(items.filter(item => item.group === "作业").map(item => item.hint),
    ["作业 · 训练", "作业 · 训练", "作业 · 评估"], "作业右侧提示应带任务类型");
  assert.ok(api.calls.every(path => path.includes("q=%E7%8C%AB%E5%9B%BE") && path.includes(`page_size=${SEARCH_PAGE_SIZE}`)),
    "每路请求都应带编码后的查询词与每页 5 条");
  assert.equal(api.calls.length, 9, "应恰好发 9 路请求");
});

test("搜索直达：查询词少于 2 字或无工作空间时不发请求", async () => {
  const api = stubApi([]);
  assert.deepEqual(await searchPaletteItems(api, "ws1", "猫"), [], "单字查询应直接返回空数组");
  assert.deepEqual(await searchPaletteItems(api, "ws1", "  "), [], "纯空白查询应直接返回空数组");
  assert.deepEqual(await searchPaletteItems(api, "", "猫图"), [], "无工作空间应直接返回空数组");
  assert.deepEqual(await searchPaletteItems(api, null, "猫图"), [], "工作空间为空应直接返回空数组");
  assert.equal(api.calls.length, 0, "上述情形均不应发请求");
});

test("搜索直达：单路失败静默跳过，其他路结果照常返回", async () => {
  const api = stubApi([
    ["/workspaces/ws1/jobs?kind=train", new Error("403")],
    ["/workspaces/ws1/jobs?kind=evaluate", []],
    ["/workspaces/ws1/jobs?kind=service", []],
    ["/workspaces/ws1/dataset-catalog", [{ id: "d1", name: "猫图数据集" }]],
    ["/workspaces/ws1/model-catalog", new Error("500")],
    ["/workspaces/ws1/project-catalog", []],
    ["/workspaces/ws1/resources", []],
    ["/workspaces/ws1/data-operations", []],
    ["/workspaces/ws1/annotation-batches", []],
  ]);
  const items = await searchPaletteItems(api, "ws1", "猫图");
  assert.deepEqual(items.map(item => [item.group, item.label]), [["数据集", "猫图数据集"]], "失败的两路应被跳过");
});

test("可见条目：已筛命令在前、搜索结果在后，无搜索结果时只有命令", () => {
  const searchResults = [
    { label: "猫图分类", group: "作业", href: "/runs/j1" },
    { label: "猫图数据集", group: "数据集", href: "/datasets/d1" },
  ];
  const items = visiblePaletteItems(memberCtx, { query: "工作台", searchResults });
  assert.ok(items[0].label === "工作台", "首项应为已筛命令");
  assert.deepEqual(items.slice(-2), searchResults, "搜索结果应排在命令之后");
  const onlyCommands = visiblePaletteItems(memberCtx, { query: "工作台" });
  assert.ok(onlyCommands.every(item => item.group !== "作业" && item.group !== "数据集"),
    "未填搜索结果时不应出现搜索组");
  assert.deepEqual(visiblePaletteItems(memberCtx, {}), paletteCommands(memberCtx), "空 modal 时应返回全部命令");
});

test("列表渲染：搜索项右侧提示用 hint 而非组名，作业按任务类型区分", () => {
  const html = paletteListHtml([
    { label: "猫图分类", group: "作业", hint: "作业 · 训练", href: "/runs/j1" },
    { label: "猫图数据集", group: "数据集", href: "/datasets/d1" },
  ], 1);
  assert.ok(html.includes('data-action="command-palette-run" data-id="/runs/j1"'), "作业项应直达详情页");
  assert.ok(html.includes('<span class="command-palette-hint">作业 · 训练</span>'), "作业项右侧应显示任务类型");
  assert.ok(html.includes('<span class="command-palette-hint">数据集</span>'), "无 hint 的搜索项右侧仍显示组名");
  assert.ok(html.includes('class="command-palette-item is-active"'), "第二项被选中时应高亮");
  assert.ok(html.includes('<div class="command-palette-group">作业</div>'), "应有作业分组标题");
  assert.ok(html.includes('<div class="command-palette-group">数据集</div>'), "应有数据集分组标题");
  assert.ok(html.indexOf("作业</div>") < html.indexOf("数据集</div>"), "作业组应在数据集组之前");
});

test("弹窗：输入框占位与页脚文案说明可搜索作业 / 数据集 / 模型 / 训练项目", () => {
  const dialog = commandPaletteDialog({}, memberCtx);
  assert.ok(dialog.fields.includes("输入命令，或作业 / 数据集 / 模型 / 训练项目 / 计算节点 / 数据处理任务 / 标注批次名称…"), "占位文案应说明可搜七类内容");
  assert.ok(dialog.fields.includes("输入名称可搜索作业 / 数据集 / 模型 / 训练项目 / 计算节点 / 数据处理任务 / 标注批次"), "页脚应说明搜索直达");
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage61-5", () => {
  assert.equal(ASSET_VERSION, "stage61-5");
  assert.equal(SEARCH_MIN_LENGTH, 2, "搜索最短查询词为 2 字");
  assert.equal(SEARCH_PAGE_SIZE, 5, "每类搜索结果最多 5 条");
});
