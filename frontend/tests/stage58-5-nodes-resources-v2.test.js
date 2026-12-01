// Stage 58-5 节点与资源页再改：资源总览 hero 带（主次分层数字 + 利用率
// 可视化）取代 56-5 的统计卡片行，设备页节点按状态分在线/未在线两组，
// 节点卡片与节点详情加节点级利用率条；未上报显示“—”不冒充 0；
// mock 徽标与提示口径保留；侧边栏不动。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { ASSET_VERSION } from "../live/ui/version.js";
import { renderCompute } from "../live/compute.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const tokensCss = readFileSync(join(root, "live", "ui", "tokens.css"), "utf8");

const workspace = { id: "wsp_1", name: "研发组" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "", groups: [],
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true } },
  access: { actions: ["models.read", "models.write", "datasets.read", "datasets.write", "training.read", "training.write",
    "services.write", "services.invoke", "assistants.use", "resources.read", "resources.manage"], quota: {}, role: "admin" },
  templates: [{ id: "text-classifier-v1", task_type: "text_classification", name: "文本分类" }] };
const pagination = { total: 2, page: 1, page_size: 20 };
// 在线节点：GPU 上报利用率 40%、显存 4096/8192，CPU 未上报。
const onlineNode = { id: "nod_1", name: "GPU 开发机", workspace_id: "wsp_1", status: "在线", slots: 2,
  inventory: { hostname: "host", platform: "Windows", cpu_count: 8, memory_mb: 16000, runtime: { cuda_available: true, torch_version: "2.5" } },
  devices: [
    { id: "dev_gpu", name: "RTX 4060", kind: "cuda", hardware_id: "GPU-1111", purpose: "training", present: true, memory_mb: 8192, metrics: { utilization: 40, used_memory_mb: 4096 }, status: "占用", reserved_execution_id: "exe_1" },
    { id: "dev_cpu", name: "CPU", kind: "cpu", hardware_id: "CPU-2222", purpose: "shared", present: true, memory_mb: 16000, metrics: { utilization: null, used_memory_mb: null }, status: "空闲" },
  ] };
// 未在线节点：GPU 利用率 20%、显存 2048/8192，CPU 利用率 60%、内存 8000/16000。
const offlineNode = { id: "nod_2", name: "旧训练机", workspace_id: "wsp_1", status: "离线", slots: 2,
  inventory: { hostname: "host2", platform: "Linux", cpu_count: 16, memory_mb: 32000, runtime: { cuda_available: true, torch_version: "2.5" } },
  devices: [
    { id: "dev_gpu2", name: "RTX 3090", kind: "cuda", hardware_id: "GPU-3333", purpose: "training", present: true, memory_mb: 8192, metrics: { utilization: 20, used_memory_mb: 2048 }, status: "空闲" },
    { id: "dev_cpu2", name: "CPU", kind: "cpu", hardware_id: "CPU-4444", purpose: "shared", present: true, memory_mb: 16000, metrics: { utilization: 60, used_memory_mb: 8000 }, status: "空闲" },
  ] };
const summary = { nodes: { online: 1, total: 2 },
  cpu: { occupied: 0, total: 2, disconnected_occupied: 0 },
  cuda: { occupied: 1, total: 2, disconnected_occupied: 1 } };
const computeCtx = { ...base, path: "/admin/resources",
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["resources.read", "resources.manage"] } },
  data: { data: [onlineNode, offlineNode], summary, runtime: { local_enabled: true, runtimes: [{ id: "llm", configured: true, name: "Qwen" }] }, pagination } };

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("资源总览 hero：主次分层数字 + 利用率可视化，取代统计卡片行", () => {
  const html = check(renderCompute(computeCtx), "资源监控设备页");
  assert.ok(html.includes('<section class="ds-resource-hero">'), "资源汇总应走 hero 带");
  assert.ok(!html.includes('class="ds-stat-strip'), "统计卡片行应已撤下");
  assert.ok(html.includes("在线节点") && html.includes("<strong>1 / 2</strong>"), "主指标应为在线节点 1 / 2");
  assert.ok(html.includes('href="#/admin/resources?tab=nodes"'), "主指标应链向节点表");
  assert.ok(html.includes("CPU 占用") && html.includes("<strong>0 / 2</strong>"), "CPU 占用应保留");
  assert.ok(html.includes("GPU 占用") && html.includes("<strong>1 / 2</strong>"), "GPU 占用应保留");
  assert.ok(html.includes("失联占用") && html.includes("ds-resource-hero-item is-active"), "失联占用大于 0 时应主色高亮");
  // 利用率可视化：CPU 平均利用率只计已上报的旧训练机 60%，GPU 平均 (40+20)/2=30%，
  // 显存占用 (4096+2048)/(8192+8192)=37.5%→38%，内存占用 8000/16000=50%。
  assert.ok(html.includes("CPU 平均利用率") && html.includes("<strong>60%</strong>") && html.includes('data-progress="60"'), "CPU 平均利用率应为 60%");
  assert.ok(html.includes("GPU 平均利用率") && html.includes("<strong>30%</strong>") && html.includes('data-progress="30"'), "GPU 平均利用率应为 30%");
  assert.ok(html.includes("显存占用 38%") && html.includes("内存占用 50%"), "显存/内存占用比应保留");
  assert.ok(tokensCss.includes(".ds-resource-hero-main strong{display:block;font-size:40px"), "主指标应为 40px 大数字");
  assert.ok(tokensCss.includes(".ds-resource-hero-item strong{display:block;font-size:var(--text-stat)"), "次指标应为 24px");
  assert.ok(tokensCss.includes("@media(max-width:767px){\n.ds-resource-hero{flex-direction:column}"), "窄屏 hero 应纵向堆叠");
});

test("节点分组：在线组在前、未在线组在后，组头给节点数与组平均利用率", () => {
  const html = check(renderCompute(computeCtx), "资源监控设备页");
  assert.ok(html.includes('<section class="ds-node-group is-online">'), "在线节点组应在前");
  assert.ok(html.includes('<section class="ds-node-group">'), "未在线节点组应在后");
  const onlineAt = html.indexOf("在线节点</h2>");
  const offlineAt = html.indexOf("未在线节点</h2>");
  assert.ok(onlineAt > 0 && offlineAt > onlineAt, "在线组标题应在未在线组标题之前");
  assert.ok(html.indexOf("GPU 开发机") > onlineAt && html.indexOf("GPU 开发机") < offlineAt, "在线节点应在在线组内");
  assert.ok(html.indexOf("旧训练机") > offlineAt, "未在线节点应在未在线组内");
  assert.ok(html.includes("1 个节点"), "组头应给节点数");
  assert.equal(html.split("1 个节点").length - 1, 2, "两组组头各应给 1 个节点");
  // 组平均利用率：在线组只计 GPU 40% → 40%，未在线组 (60+20)/2=40%。
  assert.equal(html.split("平均利用率 40%").length - 1, 2, "两组组头都应给组平均利用率 40%");
  assert.ok(html.includes("演示节点") === false, "无演示节点时不应出现演示徽标");
  const onlyOnline = check(renderCompute({ ...computeCtx, data: { ...computeCtx.data, data: [onlineNode], summary: { ...summary, nodes: { online: 1, total: 1 } }, pagination: { total: 1, page: 1, page_size: 20 } } }), "仅在线节点");
  assert.ok(onlyOnline.includes("在线节点</h2>") && !onlyOnline.includes("未在线节点</h2>"), "空组不应渲染");
});

test("节点卡片利用率条：每类设备一行，未上报显示横线不冒充 0", () => {
  const html = check(renderCompute(computeCtx), "资源监控设备页");
  assert.ok(html.includes('class="ds-node-util"'), "节点卡片应有利用率条");
  const onlineCard = html.slice(html.indexOf("GPU 开发机"), html.indexOf("旧训练机"));
  assert.ok(onlineCard.includes("GPU") && onlineCard.includes("<strong>40%</strong>") && onlineCard.includes('data-progress="40"'), "在线节点 GPU 行应为 40%");
  assert.ok(onlineCard.includes("显存占用 50%"), "在线节点显存占用比应为 50%");
  assert.ok(onlineCard.includes("CPU") && onlineCard.includes("<strong>—</strong>") && onlineCard.includes("内存 —"), "未上报的 CPU 行应显示横线");
  const offlineCard = html.slice(html.indexOf("旧训练机"));
  assert.ok(offlineCard.includes("<strong>60%</strong>") && offlineCard.includes("内存占用 50%"), "未在线节点 CPU 行应为 60% 与内存占用 50%");
  assert.ok(offlineCard.includes("<strong>20%</strong>") && offlineCard.includes("显存占用 25%"), "未在线节点 GPU 行应为 20% 与显存占用 25%");
  assert.ok(!html.includes('data-progress="0"'), "未上报利用率不应冒充 0%");
  assert.ok(tokensCss.includes(".ds-node-util-row .live-progress{display:block;flex:1"), "利用率条应占满行宽");
});

test("节点详情：元数据网格后同样有节点级利用率条", () => {
  const html = check(renderCompute({ ...computeCtx, data: { ...computeCtx.data, detail: onlineNode, history: null } }), "节点详情");
  assert.ok(html.includes('class="ds-node-util"'), "节点详情应有利用率条");
  assert.ok(html.indexOf('class="ds-node-util"') > html.indexOf('class="ds-meta-grid"'), "利用率条应在元数据网格之后");
  assert.ok(html.indexOf('class="ds-node-util"') < html.indexOf("设备清单"), "利用率条应在设备清单之前");
  assert.ok(html.includes("<strong>40%</strong>") && html.includes("显存占用 50%"), "详情利用率条口径应与列表一致");
  assert.ok(html.includes("暂无历史采样"), "无历史采样时空态应保留");
});

test("分页超过一页时 hero 注明利用率按当前页统计，单页时不出现", () => {
  const multi = check(renderCompute({ ...computeCtx, data: { ...computeCtx.data, pagination: { total: 25, page: 1, page_size: 20 } } }), "分页资源页");
  assert.ok(multi.includes("按当前页设备统计"), "多页时应注明利用率口径");
  const single = check(renderCompute(computeCtx), "单页资源页");
  assert.ok(!single.includes("按当前页设备统计"), "单页时不应出现该注明");
});

test("对抗数据：缺失 inventory 与 devices 的节点不崩溃、分组与利用率条兜底", () => {
  const bare = { id: "nod_3", name: "未探测节点", workspace_id: "wsp_1", status: "离线", slots: 0 };
  const html = check(renderCompute({ ...computeCtx, data: { ...computeCtx.data, data: [bare], summary: { ...summary, nodes: { online: 0, total: 1 } }, pagination: { total: 1, page: 1, page_size: 20 } } }), "未探测节点");
  assert.ok(html.includes("未探测节点") && html.includes("—"), "缺失字段应显示横线");
  assert.ok(html.includes("未在线节点</h2>"), "未探测节点应进未在线组");
  assert.ok(!html.includes('class="ds-node-util"'), "无设备时不应渲染利用率条");
  assert.ok(html.includes("在线节点") && html.includes("<strong>0 / 1</strong>"), "主指标 0 / 1 应正常显示");
  const detail = check(renderCompute({ ...computeCtx, data: { ...computeCtx.data, detail: bare, history: null } }), "未探测节点详情");
  assert.ok(detail.includes("未探测节点") && !detail.includes('class="ds-node-util"'), "详情无设备时同样不渲染利用率条");
});

test("新旧对比：hero 与分组取代平铺卡片流，节点卡片与筛选口径保留", () => {
  const html = check(renderCompute(computeCtx), "资源监控设备页");
  assert.ok(!html.includes('class="ds-stat-strip'), "旧统计卡片行不应再出现");
  assert.ok(html.includes('<section class="ds-resource-hero">') && html.includes('<section class="ds-node-group'), "新版应为 hero + 分组两级结构");
  assert.ok(html.includes('<article class="card ds-node-card">'), "节点卡片本身应保留");
  assert.ok(html.includes('class="ds-filter-bar"') && html.includes("搜索节点"), "筛选横条口径应保留");
  assert.ok(html.includes("共 2 个计算节点"), "页头副标题应给节点总数");
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage57-10", () => {
  assert.equal(ASSET_VERSION, "stage57-10");
});
