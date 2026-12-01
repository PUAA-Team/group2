// Stage 56-5 节点与资源页重做：节点卡片（健康状态、设备清单、利用率条）、
// 资源目录表格与筛选行、资产页信息密度优化；mock 徽标与提示口径保留且与
// 新卡片样式协调；侧边栏不动。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { ASSET_VERSION } from "../live/ui/version.js";
import { dsNodeCard } from "../live/ui/components.js";
import { renderCompute } from "../live/compute.js";
import { historyHtml } from "../live/governance.js";
import { renderAssetCatalog, renderProjectCatalog } from "../live/catalog.js";
import { renderProjectDetail } from "../live/projects.js";
import { renderAssets, renderAssetDetail } from "../live/pages/assets.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const tokensCss = readFileSync(join(root, "live", "ui", "tokens.css"), "utf8");

const workspace = { id: "wsp_1", name: "研发组" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "", groups: [],
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true } },
  access: { actions: ["models.read", "models.write", "datasets.read", "datasets.write", "training.read", "training.write",
    "services.write", "services.invoke", "assistants.use", "resources.read", "resources.manage"], quota: {}, role: "admin" },
  templates: [{ id: "text-classifier-v1", task_type: "text_classification", name: "文本分类" }] };
const pagination = { total: 1, page: 1, page_size: 20 };
const XSS = "<script>alert(1)</script>";

const node = { id: "nod_1", name: "GPU 开发机", workspace_id: "wsp_1", status: "在线", slots: 2,
  inventory: { hostname: "host", platform: "Windows", cpu_count: 8, memory_mb: 16000, runtime: { cuda_available: true, torch_version: "2.5" } },
  devices: [
    { id: "dev_gpu", name: "RTX 4060", kind: "cuda", hardware_id: "GPU-1111", purpose: "training", present: true, memory_mb: 8188, metrics: { utilization: 45, used_memory_mb: 4094 }, status: "占用", reserved_execution_id: "exe_1" },
    { id: "dev_cpu", name: "CPU", kind: "cpu", hardware_id: "CPU-2222", purpose: "shared", present: true, memory_mb: 16000, metrics: { utilization: null, used_memory_mb: null }, status: "空闲" },
  ] };
const summary = { nodes: { online: 1, total: 1 },
  cpu: { occupied: 0, total: 1, disconnected_occupied: 0 },
  cuda: { occupied: 1, total: 1, disconnected_occupied: 1 } };
const computeCtx = { ...base, path: "/admin/resources",
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["resources.read", "resources.manage"] } },
  data: { data: [node], summary, runtime: { local_enabled: true, runtimes: [{ id: "llm", configured: true, name: "Qwen" }] }, pagination } };

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("dsNodeCard：标题 HTML 原样输出（节点名链接 + 徽标），操作区与内容区齐全", () => {
  const html = dsNodeCard(`<a href="#/monitor?node=nod_1">GPU 开发机</a><span class="badge">在线</span>`, "<p>内容</p>", "<button>配置</button>");
  assert.ok(html.includes('<article class="card ds-node-card">'), "应渲染节点卡片");
  assert.ok(html.includes('<div class="ds-node-card-head"><h2><a href="#/monitor?node=nod_1">GPU 开发机</a>'), "标题应按 HTML 原样输出");
  assert.ok(html.includes("<button>配置</button>") && html.includes("<p>内容</p>"));
  assert.ok(tokensCss.includes(".ds-node-card-head{display:flex;align-items:center;justify-content:space-between"), "标题行应为左右分布");
  assert.ok(tokensCss.includes(".ds-node-card .device-cards{margin-bottom:0}"), "卡内设备网格不应另加下边距");
  assert.ok(tokensCss.includes("@media(max-width:767px){.ds-node-card-head{flex-wrap:wrap}}"), "窄屏标题行应换行");
});

test("资源监控设备页：节点成卡片，含元数据网格与设备卡片，汇总走统计卡片行", () => {
  const html = check(renderCompute(computeCtx), "资源监控设备页");
  assert.ok(html.includes('<article class="card ds-node-card">'), "节点应渲染为卡片");
  assert.ok(html.includes('class="ds-meta-grid"') && html.includes("<dt>空间</dt>") && html.includes("<dt>系统</dt>") && html.includes("<dt>GPU</dt>") && html.includes("<dt>最近心跳</dt>"), "节点卡片应有元数据网格");
  assert.ok(html.includes('class="device-cards"') && html.includes('class="device-card"'), "设备仍应渲染为卡片网格");
  assert.ok(html.includes("RTX 4060") && html.includes("45%") && html.includes('data-progress="45"'), "利用率条应保留");
  assert.ok(html.includes('class="ds-resource-hero'), "资源汇总应走总览 hero 带");
  assert.ok(html.includes("在线节点") && html.includes("1 / 1") && html.includes('href="#/admin/resources?tab=nodes"'), "在线节点卡应链向节点表");
  assert.ok(html.includes("失联占用") && html.includes("ds-resource-hero-item is-active"), "失联占用大于 0 时应主色高亮");
  assert.ok(html.includes('class="ds-filter-bar"') && html.includes("搜索节点"), "筛选行应收进筛选横条");
  assert.ok(html.includes("共 1 个计算节点"), "页头副标题应给节点总数");
  assert.ok(html.includes("配置") && html.includes("探测"), "节点卡片操作区应保留配置与探测");
});

test("资源监控节点表：进区块卡片、无框表格，行高 44px", () => {
  const html = check(renderCompute({ ...computeCtx, params: new URLSearchParams("tab=nodes") }), "计算节点表");
  assert.ok(html.includes('<section class="ds-section">'), "节点表应进无框区块卡片");
  assert.ok(html.includes("<th>节点</th>") && html.includes("<th>最近心跳</th>"), "表头应保留");
  assert.ok(html.includes("GPU 开发机") && html.includes("在线"), "节点行应保留");
  assert.ok(html.includes('class="ds-resource-table"'), "表格应包行密度修饰类");
  assert.ok(tokensCss.includes(".ds-resource-table .table td{height:44px}"), "资源表行高应为 44px");
  const empty = check(renderCompute({ ...computeCtx, params: new URLSearchParams("tab=nodes"), data: { data: [], summary, pagination: { total: 0, page: 1, page_size: 20 } } }), "计算节点空表");
  assert.ok(empty.includes("暂无计算节点") && !empty.includes('<section class="ds-section">'), "空表不应渲染区块卡片");
});

test("节点详情：页头副标题、元数据网格、设备清单与历史监控进卡片", () => {
  const html = check(renderCompute({ ...computeCtx, data: { ...computeCtx.data, detail: node, history: null } }), "节点详情");
  assert.ok(html.includes("host · Windows"), "页头副标题应为主机名与系统");
  assert.ok(html.includes('class="ds-meta-grid"') && html.includes("<dt>主机</dt>") && html.includes("<dt>Worker 状态</dt>"), "关键信息应走元数据网格");
  assert.ok(html.includes("设备清单") && html.includes('class="device-cards"'), "设备清单应进区块卡片");
  assert.ok(html.includes("暂无历史采样"), "无历史采样时空态应保留");
  assert.ok(html.includes("console-history-filters") && html.includes("监控时段"), "历史筛选控件应保留");
  const history = historyHtml({ sampling_seconds: 30, points: [{ at: "2026-11-27T00:00:00Z", utilization: 50 }] });
  assert.ok(history.includes('class="ds-section-card-head"') && history.includes("历史监控"), "历史监控标题行应走区块卡片标题口径");
  assert.ok(tokensCss.includes(".execution-chart .ds-section-card-head{margin-top:0}"), "历史监控标题行上边距口径应补齐");
  const withErrors = check(renderCompute({ ...computeCtx, data: { ...computeCtx.data, detail: { ...node, inventory: { ...node.inventory, errors: ["探测失败"] } }, history: null } }), "节点详情探测结果");
  assert.ok(withErrors.includes("探测结果") && withErrors.includes("探测失败"), "探测结果应进区块卡片");
});

test("节点卡片 mock 口径：演示节点徽标保留，错配提示只在详情页出现", () => {
  const mockNode = { ...node, name: "mock-gpu", devices: [{ ...node.devices[0], name: "mock-rtx" }, node.devices[1]] };
  const html = check(renderCompute({ ...computeCtx, data: { ...computeCtx.data, data: [mockNode] } }), "演示节点列表");
  assert.ok(html.includes("演示节点"), "演示节点徽标应保留");
  assert.ok(!html.includes("既有演示设备又有真实设备"), "混合提示只在详情页出现，列表不应出现");
  const detail = check(renderCompute({ ...computeCtx, data: { ...computeCtx.data, detail: mockNode, history: null } }), "演示节点详情");
  assert.ok(detail.includes("演示节点") && detail.includes("既有演示设备又有真实设备"), "详情页应同时有徽标与混合提示");
});

test("接入新节点页：连接状态进区块卡片，状态徽标在标题行", () => {
  const html = check(renderCompute({ ...computeCtx, params: new URLSearchParams("tab=connect"),
    resourceConnection: { id: "enr_1", command: "do secret-code", display_command: "do <一次性接入码>" },
    data: { ...computeCtx.data, connectionReceipt: { status: "等待连接" } } }), "接入新节点");
  assert.ok(html.includes("连接状态") && html.includes("等待连接"), "连接状态与徽标应保留");
  assert.ok(html.includes("执行命令") && html.includes("do &lt;一次性接入码&gt;"), "接入命令应转义输出");
});

test("对抗数据：缺失 inventory 与 devices 的节点不崩溃、不泄露 undefined/NaN", () => {
  const bare = { id: "nod_2", name: "未探测节点", workspace_id: "wsp_1", status: "离线", slots: 0 };
  const html = check(renderCompute({ ...computeCtx, data: { ...computeCtx.data, data: [bare] } }), "未探测节点");
  assert.ok(html.includes("未探测节点") && html.includes("—"), "缺失字段应显示横线");
  assert.ok(html.includes("ds-node-card"), "缺失字段时节点卡片仍应渲染");
});

test("资产目录：页头副标题给总数，筛选行收进横条，列表视图进区块卡片", () => {
  const datasets = [{ id: "d1", name: "评论数据", task_type: "text_classification", archived: false,
    latest_version: { id: "v1", number: 2, sample_count: 1200, format: "csv", status: "available", created_at: "2026-11-27T00:00:00Z" }, created_at: "2026-11-27T00:00:00Z" }];
  const html = check(renderAssetCatalog("datasets", { ...base, data: { data: datasets, pagination } }), "数据集目录");
  assert.ok(html.includes("共 1 个数据集"), "页头副标题应给总数");
  assert.ok(html.includes('class="ds-filter-bar"'), "筛选行应收进横条");
  assert.ok(html.includes('class="catalog-grid console-catalog"'), "卡片网格类名应保留（22-4 口径）");
  assert.ok(tokensCss.includes(".catalog-grid.console-catalog .catalog-card{padding:var(--space-4) var(--space-4) 0}"), "目录卡片内边距应收紧");
  const list = check(renderAssetCatalog("datasets", { ...base, params: new URLSearchParams("view=list"), data: { data: datasets, pagination } }), "数据集目录列表");
  assert.ok(list.includes("<th>数据集名称</th>") && list.includes("<th>样本数</th>"), "列表表头应保留");
  assert.ok(list.includes('<section class="ds-section">') && !list.includes('class="catalog-grid console-catalog"'), "列表视图应进无框区块卡片、不渲染卡片网格");
  const projects = check(renderProjectCatalog({ ...base, data: { data: [], pagination: { total: 0, page: 1, page_size: 20 } } }), "训练项目空");
  assert.ok(projects.includes("共 0 个训练项目") && projects.includes("暂无训练项目"), "项目目录副标题与空态应保留");
});

test("项目详情：页头副标题、元数据网格、最近实验进区块卡片", () => {
  const item = { id: "p1", name: "文本分类", description: "实验项目", archived: false, job_count: 2, active_count: 1,
    best_accuracy: 0.9, created_at: "2026-11-27T00:00:00Z",
    recent_jobs: [{ id: "j1", name: "任务一", model_name: "模型A", status: "succeeded", created_at: "2026-11-27T00:00:00Z" }] };
  const html = check(renderProjectDetail({ ...base, data: { project: item } }), "项目详情");
  assert.ok(html.includes("训练 2 次 · 活跃 1 个任务"), "页头副标题应给训练次数与活跃任务");
  assert.ok(html.includes('class="ds-meta-grid"') && html.includes("<dt>最高准确率</dt>") && html.includes("90.0%"), "关键信息应走元数据网格");
  assert.ok(html.includes("最近实验") && html.includes("任务一") && html.includes("全部实验"), "最近实验应进区块卡片");
  const empty = check(renderProjectDetail({ ...base, data: { project: { ...item, recent_jobs: [] } } }), "项目详情空实验");
  assert.ok(empty.includes("暂无训练任务"), "无实验时空态应保留");
});

test("管理端资产表：页头副标题、筛选横条、列表进区块卡片", () => {
  const rows = [{ id: "d1", name: "评论数据", task_type: "text_classification", created_at: "2026-11-27T00:00:00Z", latest_version: { number: 3, sample_count: 100 } }];
  const html = check(renderAssets("datasets", { ...base, path: "/admin/datasets", data: { data: rows, pagination } }), "管理端数据集列表");
  assert.ok(html.includes("共 1 个数据集") && html.includes("v3 · 100 样本"), "副标题与版本样本数应保留");
  assert.ok(html.includes('class="ds-filter-bar"') && html.includes('<section class="ds-section">'), "筛选横条与区块卡片应齐全");
  assert.ok(html.includes("<th>数据集名称</th>") && html.includes("<th>内容</th>"), "表头应保留");
});

test("资产详情：汇总条保留三列结构并走新卡片样式，元数据与版本表进卡片", () => {
  const detail = { item: { id: "d1", name: "评论数据", task_type: "text_classification", description: XSS, created_at: "2026-11-27T00:00:00Z" },
    versions: { data: [
      { id: "v1", number: 1, filename: "train.csv", format: "csv", sample_count: 800, size_bytes: 1536, status: "available", provenance: { partition: "train" }, created_at: "2026-11-26T00:00:00Z" },
      { id: "v2", number: 2, filename: "test.csv", format: null, sample_count: null, size_bytes: null, status: "needs_annotation", provenance: {}, created_at: "2026-11-27T00:00:00Z" },
    ] },
    preview: { total: 2, samples: [{ text: "好评", label: "正" }, { text: "差评", label: "负" }] } };
  const html = check(renderAssetDetail("datasets", { ...base, data: detail }), "数据集详情");
  assert.ok(html.includes("console-summary-three") && html.includes("ds-asset-summary"), "汇总条应保留三列结构并加新修饰类");
  assert.ok(html.includes("最新版本") && html.includes("<strong>v2</strong>"), "汇总条应显示最新版本 v2");
  assert.ok(html.includes("样本总数") && html.includes("<strong>800</strong>") && html.includes("1.5 KiB"), "样本总数与文件总大小应保留");
  assert.ok(html.includes('class="ds-meta-grid"') && html.includes("<dt>登记时间</dt>"), "元数据应走元数据网格");
  assert.ok(html.includes("历史版本") && html.includes("<th>文件</th>") && html.includes("train.csv"), "版本表应进区块卡片");
  assert.ok(html.includes('id="samples"') && html.includes("样本预览") && html.includes("共 2 条"), "样本预览应进区块卡片并保留锚点");
  assert.ok(tokensCss.includes(".console-summary.ds-asset-summary{border:1px solid var(--line)"), "汇总条应有边框卡片样式");
  assert.ok(tokensCss.includes(".ds-filter-bar{margin-bottom:var(--space-5)"), "筛选横条应有卡片样式与下边距");
  assert.ok(!html.includes(XSS) && html.includes("&lt;script&gt;"), "注入内容应转义");
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage57-10", () => {
  assert.equal(ASSET_VERSION, "stage57-10");
});
