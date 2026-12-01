// Stage 57-8 命令面板搜索覆盖训练项目（57-6 残留，57 方向第八个新功能）。
// 复用已有 project-catalog 接口的 q 搜索（GET /workspaces/{id}/project-catalog），
// 不新增接口、不改后端；每类最多 5 条，训练项目排在模型之后。
import test from "node:test";
import assert from "node:assert/strict";
import {
  SEARCH_PAGE_SIZE, commandPaletteDialog, paletteListHtml, searchPaletteItems,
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

test("搜索直达：训练项目一路排在模型之后，跳转 /projects/{id}、右侧提示为组名", async () => {
  const api = stubApi([
    ["/workspaces/ws1/jobs?kind=train", [{ id: "j1", name: "猫图分类" }]],
    ["/workspaces/ws1/jobs?kind=evaluate", []],
    ["/workspaces/ws1/jobs?kind=service", []],
    ["/workspaces/ws1/dataset-catalog", []],
    ["/workspaces/ws1/model-catalog", [{ id: "m1", name: "猫图模型" }]],
    ["/workspaces/ws1/project-catalog", [{ id: "p1", name: "猫图项目" }, { id: "p2", name: "猫图二期" }]],
    ["/workspaces/ws1/resources", []],
    ["/workspaces/ws1/data-operations", []],
    ["/workspaces/ws1/annotation-batches", []],
  ]);
  const items = await searchPaletteItems(api, "ws1", "猫图");
  assert.deepEqual(items.map(item => [item.group, item.label, item.href]), [
    ["作业", "猫图分类", "/runs/j1"],
    ["模型", "猫图模型", "/models/m1"],
    ["训练项目", "猫图项目", "/projects/p1"],
    ["训练项目", "猫图二期", "/projects/p2"],
  ], "训练项目应排在模型之后（61-5 起其后还有计算节点/数据处理/标注批次三组，本桩三路均为空）");
  assert.ok(api.calls.find(path => path.startsWith("/workspaces/ws1/project-catalog")),
    "应调 project-catalog 接口");
  assert.ok(api.calls.every(path => path.includes("q=%E7%8C%AB%E5%9B%BE") && path.includes(`page_size=${SEARCH_PAGE_SIZE}`)),
    "训练项目一路同样带编码后的查询词与每页 5 条");
  assert.equal(api.calls.length, 9, "应恰好发 9 路请求");
  const html = paletteListHtml(items, 3);
  assert.ok(html.includes('<div class="command-palette-group">训练项目</div>'), "应有训练项目分组标题");
  assert.ok(html.includes('data-action="command-palette-run" data-id="/projects/p2"'), "训练项目项应直达项目详情页");
  assert.ok(html.includes('<span class="command-palette-hint">训练项目</span>'), "训练项目无 hint 时右侧应显示组名");
});

test("搜索直达：训练项目一路失败静默跳过，其他路结果照常返回", async () => {
  const api = stubApi([
    ["/workspaces/ws1/jobs?kind=train", [{ id: "j1", name: "猫图分类" }]],
    ["/workspaces/ws1/jobs?kind=evaluate", []],
    ["/workspaces/ws1/jobs?kind=service", []],
    ["/workspaces/ws1/dataset-catalog", [{ id: "d1", name: "猫图数据集" }]],
    ["/workspaces/ws1/model-catalog", []],
    ["/workspaces/ws1/project-catalog", new Error("403")],
    ["/workspaces/ws1/resources", []],
    ["/workspaces/ws1/data-operations", []],
    ["/workspaces/ws1/annotation-batches", []],
  ]);
  const items = await searchPaletteItems(api, "ws1", "猫图");
  assert.deepEqual(items.map(item => [item.group, item.label]), [
    ["作业", "猫图分类"],
    ["数据集", "猫图数据集"],
  ], "失败的训练项目一路应被跳过");
});

test("弹窗：输入框占位与页脚文案说明可搜四类内容，空态文案不变", () => {
  const dialog = commandPaletteDialog({}, memberCtx);
  assert.ok(dialog.fields.includes("输入命令，或作业 / 数据集 / 模型 / 训练项目 / 计算节点 / 数据处理任务 / 标注批次名称…"), "占位文案应说明可搜七类内容");
  assert.ok(dialog.fields.includes("输入名称可搜索作业 / 数据集 / 模型 / 训练项目 / 计算节点 / 数据处理任务 / 标注批次"), "页脚应说明搜索直达");
  assert.equal(paletteListHtml([]), '<div class="command-palette-empty">没有匹配的命令或内容</div>', "空态文案应保持不变");
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage61-5", () => {
  assert.equal(ASSET_VERSION, "stage61-5");
});
