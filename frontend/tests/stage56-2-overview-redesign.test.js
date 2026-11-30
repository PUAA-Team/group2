// Stage 56-2 工作台总览页重做（2026-11-30）：统计卡片行改为四项健康信号，
// 最近训练、节点健康、快捷入口、近期操作全部改走 sectionCard，底部双栏网格。
// Stage 58-2（2026-11-30）已取代 56-2 版式：指标区改为 hero 带（主指标大
// 数字 + 次指标竖线分隔），内容分区改为 主栏/侧栏两栏仪表盘布局（主栏为
// 最近训练状态点列表、侧栏为节点健康/快捷入口/近期操作三张卡片），不再用
// statStrip/sectionCard/ds-home-bottom/ds-quick-grid/ds-node-health；
// 本文件断言已按 58-2 版式更新，数据口径（counts.jobs/failed、nodes 摘要、
// recent_jobs、activity、pending_items）与 56-2 一致。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { sectionCard, statStrip } from "../live/components.js";
import { renderHome } from "../live/pages/overview.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const tokensCss = readFileSync(join(root, "live", "ui", "tokens.css"), "utf8");
const consoleCss = readFileSync(join(root, "live", "console.css"), "utf8");

const workspace = { id: "wsp_1", name: "研发组", owner_id: "usr_1" };
const session = { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["workspaces.create"] } };
const base = { workspace, workspaces: [workspace], session, params: new URLSearchParams(), page: 1, q: "", groups: [],
  access: { actions: ["models.read", "models.write", "datasets.write", "members.manage", "training.read", "training.write", "services.write", "assistants.use", "resources.manage"], quota: {}, role: "admin" },
  data: {}, templates: [] };
const nodes = { nodes: { total: 3, online: 2 }, cpu: { total: 2, occupied: 1, disconnected_occupied: 0 }, cuda: { total: 1, occupied: 0, disconnected_occupied: 0 } };
const full = { ...base, data: { counts: { projects: 1, jobs: 5, active: 2, queued: 1, succeeded: 2, failed: 1, datasets: 4, models: 3 },
  nodes, recent_jobs: [], activity: [], pending_items: [] } };

test("指标 hero 带：四项健康信号、主指标大数字、训练中与失败大于 0 时高亮", () => {
  const html = renderHome(full);
  for (const label of ["训练作业", "在线节点", "训练中", "失败"]) assert.ok(html.includes(label), `缺少指标 ${label}`);
  assert.ok(html.includes('<section class="ds-dash-hero">'), "指标区应为 hero 带");
  assert.ok(html.includes('<a href="#/runs" class="ds-dash-hero-main"><strong>5</strong><span>训练作业</span></a>'), "训练作业应为主指标大数字");
  assert.ok(html.includes("<strong>2 / 3</strong>"), "在线节点应为在线/总数");
  assert.ok(html.includes('href="#/runs?status=running" class="ds-dash-hero-item is-active"'), "训练中大于 0 应高亮");
  assert.ok(html.includes('href="#/runs?status=failed" class="ds-dash-hero-item is-active"'), "失败大于 0 应高亮");
  assert.ok(html.includes('href="#/monitor"'), "在线节点应链向资源监控");
  for (const label of ["训练项目", "排队中训练", "已完成训练", "可用数据集"]) assert.ok(!html.includes(label), `旧统计卡 ${label} 应已撤下`);
  assert.ok(!html.includes("console-summary"), "总览页不应用旧 .console-summary");
  assert.ok(!html.includes("ds-stat-strip"), "总览页不再用 statStrip 卡片行");
});

test("指标 hero 带：数量为 0 不高亮，无权限/无节点数据时对应指标不出现", () => {
  const html = renderHome({ ...base, data: { counts: { jobs: 5, active: 0, failed: 0 }, recent_jobs: [], activity: [], pending_items: [] } });
  assert.ok(!html.includes("is-active"), "训练中与失败均为 0 时不应高亮");
  assert.ok(!html.includes("在线节点"), "无节点数据时不应出现在线节点指标");
  const noTraining = renderHome({ ...base, data: { counts: { projects: 1, datasets: 2 }, nodes, recent_jobs: [], activity: [], pending_items: [] } });
  assert.ok(!noTraining.includes("训练作业") && !noTraining.includes("训练中") && !noTraining.includes("失败"), "无训练权限时作业类指标应不出现");
  assert.ok(noTraining.includes("在线节点"), "节点指标只取决于节点数据，不受训练权限影响");
});

test("statStrip：按项数定列，四项宽屏四列、中屏两列；五项仍为五列", () => {
  const four = statStrip([["甲", 1, "/a", false], ["乙", 2, "/b", false], ["丙", 3, "/c", false], ["丁", 4, "/d", false]]);
  assert.ok(four.includes('<section class="ds-stat-strip ds-stat-strip--n4">'));
  assert.ok(statStrip([["甲", 1, "/a", false]]).includes('ds-stat-strip--n1'));
  assert.ok(statStrip([["甲", 1, "/a", false], ["乙", 2, "/b", false]]).includes('ds-stat-strip--n2'));
  assert.ok(statStrip([["甲", 1, "/a", false], ["乙", 2, "/b", false], ["丙", 3, "/c", false]]).includes('ds-stat-strip--n3'));
  const five = statStrip([["甲", 1, "/a", false], ["乙", 2, "/b", false], ["丙", 3, "/c", false], ["丁", 4, "/d", false], ["戊", 5, "/e", false]]);
  assert.ok(five.includes('<section class="ds-stat-strip">') && !five.includes("--n"), "五项不带列数修饰类");
  assert.ok(tokensCss.includes(".ds-stat-strip--n4{grid-template-columns:repeat(4,minmax(0,1fr))"), "四项宽屏应为四列");
  assert.ok(tokensCss.includes(".ds-stat-strip--n4{grid-template-columns:repeat(2,minmax(0,1fr))"), "四项中屏应为两列");
  assert.ok(tokensCss.includes(".ds-stat-strip--n4>a:nth-child(2n){border:0}"), "两列时第 2/4 项应去右边框");
  assert.ok(tokensCss.includes(".ds-stat-strip--n4>a:nth-child(3n){border-right:1px solid var(--line)}"), "两列时第 3 项应恢复右边框");
});

test("节点健康（侧栏）：有节点时渲染紧凑行与占用比进度条，无节点时只给空态、无数据时整块不出现", () => {
  const html = renderHome(full);
  assert.ok(html.includes("节点健康") && html.includes("资源监控"), "节点健康区块应有标题与资源监控入口");
  assert.ok(html.includes("在线节点") && html.includes("<strong>2 / 3</strong>"), "应显示在线/总数");
  assert.ok(html.includes("CPU 设备") && html.includes("<strong>1 / 2</strong>"), "应显示 CPU 设备占用");
  assert.ok(html.includes("GPU 设备") && html.includes("<strong>0 / 1</strong>"), "应显示 GPU 设备占用");
  assert.ok(html.includes('data-progress="67"') && html.includes('data-progress="50"') && html.includes('data-progress="0"'), "三行应有占用比进度条（在线 67%、CPU 50%、GPU 0%）");
  const empty = renderHome({ ...full, data: { ...full.data, nodes: { nodes: { total: 0, online: 0 }, cpu: { total: 0, occupied: 0 }, cuda: { total: 0, occupied: 0 } } } });
  assert.ok(empty.includes("节点健康") && empty.includes("暂无计算节点"), "节点总数为 0 时应给空态");
  const absent = renderHome({ ...full, data: { ...full.data, nodes: undefined } });
  assert.ok(!absent.includes("节点健康"), "无节点数据时整块不应出现");
  assert.ok(!absent.includes("undefined") && !absent.includes("NaN"));
});

test("sectionCard：frame=false 时不套卡片外框，供 table() 这类自带外框的内容使用", () => {
  const bare = sectionCard("最近训练", "<p>内容</p>", '<a class="btn">全部</a>', false);
  assert.ok(bare.includes('<section class="ds-section">') && !bare.includes("card ds-section-card"));
  assert.ok(bare.includes("<h2>最近训练</h2>") && bare.includes("<p>内容</p>") && bare.includes("全部"));
  assert.ok(sectionCard("标题", "<p>内容</p>").includes('<section class="card ds-section-card">'), "默认仍套卡片外框");
  assert.ok(tokensCss.includes(".ds-section{margin-bottom:var(--space-5)}"), "无框区块间距应与卡片一致");
});

test("区块结构：主栏最近训练为状态点列表，侧栏三张卡片，快捷入口为链接列表", () => {
  const html = renderHome(full);
  assert.ok(html.includes("最近训练") && html.includes("全部训练"), "最近训练区块应有标题与全部训练入口");
  assert.ok(html.includes('<div class="ds-dash-grid">'), "内容区应走主栏/侧栏两栏网格");
  assert.ok(html.includes('<div class="ds-dash-main">') && html.includes('<aside class="ds-dash-rail">'), "主栏与侧栏应区分");
  assert.ok(html.includes("暂无训练任务"), "无最近训练时应显示区分空态");
  assert.ok(html.includes("快捷入口") && html.includes("近期操作"), "侧栏应含快捷入口与近期操作");
  assert.ok(html.includes("暂无操作记录"), "无近期操作时应显示空态");
  assert.ok(html.includes("ds-dash-links") && !html.includes("ds-quick-grid") && !html.includes("ds-quick-tile"), "快捷入口应为链接列表、不再是磁贴网格");
  assert.ok(html.includes("新建训练") && html.includes("导入数据集") && html.includes("模型仓库"), "快捷入口应含权限内入口");
  assert.ok(html.includes("添加示例资产"), "添加示例资产按钮应留在快捷入口卡头");
  assert.equal(html.split('<section class="card ds-dash-rail-section">').length - 1, 3, "侧栏卡片应为节点健康、快捷入口、近期操作三处");
  for (const cls of ["console-home-bottom", "console-quick", "quick-link", "继续操作", "ds-home-bottom", "ds-node-health", "console-activity"]) assert.ok(!html.includes(cls), `旧结构 ${cls} 应已撤下`);
  assert.ok(tokensCss.includes(".ds-dash-grid{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(300px,1fr)"), "宽屏主栏 : 侧栏应为 1.6 : 1");
  assert.ok(tokensCss.includes(".ds-dash-hero-main strong{font-size:40px"), "主指标数字应为 40px");
  assert.ok(!tokensCss.includes(".ds-home-bottom") && !tokensCss.includes(".ds-quick-tile") && !tokensCss.includes(".ds-node-health"), "56-2 旧规则应已删除");
  assert.ok(!consoleCss.includes(".console-activity"), "旧近期操作行样式应已删除");
});

test("总览页：对抗数据与缺字段节点摘要均可渲染，不泄露 undefined/NaN", () => {
  const xss = "<script>alert(1)</script>";
  const html = renderHome({ ...full, data: { ...full.data,
    recent_jobs: [{ id: "j1", name: xss, task_type: "text_classification", status: "running", result: {}, model_name: null, dataset_name: null, created_at: "2026-11-30T00:00:00Z" }],
    activity: [{ action: "jobs.create", actor_name: xss, created_at: "2026-11-30T00:00:00Z" }],
    nodes: { nodes: { total: 1 }, cpu: {}, cuda: null } } });
  assert.ok(html.includes("&lt;script&gt;") && !html.includes("<script>alert(1)</script>"), "注入字符应转义");
  assert.ok(html.includes("最近训练") && html.includes("节点健康"), "对抗数据下区块仍应渲染");
  assert.ok(!html.includes("undefined") && !html.includes("NaN"), "缺字段时不应泄露 undefined/NaN");
  const noShortcuts = renderHome({ ...base, access: { actions: ["training.read"], quota: {}, role: "viewer" },
    data: { counts: { jobs: 1, active: 0, failed: 0 }, recent_jobs: [], activity: [], pending_items: [] } });
  assert.ok(noShortcuts.includes("用户空间"), "无快捷入口权限时应回落用户空间链接");
  assert.ok(!noShortcuts.includes("添加示例资产"), "无写入权限时不应出现添加示例资产");
});
