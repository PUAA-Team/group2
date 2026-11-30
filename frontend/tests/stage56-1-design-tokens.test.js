// Stage 56-1 设计基座：tokens + 共享组件（页面头 / 统计卡片行 / 区块卡片），
// 总览页页头与统计卡片迁到新组件作示范；侧边栏与旧 pageHeader 不动。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { dsPageHeader, sectionCard, statStrip } from "../live/components.js";
import { renderHome } from "../live/pages/overview.js";
import { pageHeader, shell } from "../live/ui/ui.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const tokensCss = readFileSync(join(root, "live", "ui", "tokens.css"), "utf8");
const rootBlock = tokensCss.match(/:root\s*\{([\s\S]*?)\}/)?.[1] || "";

const workspace = { id: "wsp_1", name: "研发组", owner_id: "usr_1" };
const session = { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["workspaces.create"] } };
const base = { workspace, workspaces: [workspace], session, params: new URLSearchParams(), page: 1, q: "", groups: [],
  access: { actions: ["models.write", "datasets.write", "members.manage", "training.read", "training.write", "services.write", "assistants.use", "resources.manage"], quota: {}, role: "admin" },
  data: {}, templates: [] };

test("tokens：灰阶 / 间距 / 字号 / 阴影变量齐全，旧变量不改值", () => {
  for (const name of ["--gray-50", "--gray-100", "--gray-200", "--gray-300", "--gray-400", "--gray-500", "--gray-600", "--gray-700", "--gray-800", "--gray-900"]) {
    assert.ok(rootBlock.includes(name), `缺少灰阶变量 ${name}`);
  }
  for (const name of ["--accent", "--accent-dark", "--accent-soft", "--space-1", "--space-4", "--space-8", "--text-xs", "--text-base", "--text-2xl", "--text-stat", "--shadow-sm", "--shadow-md", "--bp-wide", "--bp-mid"]) {
    assert.ok(rootBlock.includes(name), `缺少变量 ${name}`);
  }
  // 只做加法：:root 块里不重定义 base.css 已有的变量名。
  for (const name of ["--bg:", "--ink:", "--muted:", "--line:", "--blue:", "--radius-panel:"]) {
    assert.ok(!rootBlock.includes(name), `tokens 不应重定义 ${name}`);
  }
  assert.ok(tokensCss.includes("#276d62"), "主色仍为现有深青绿 #276d62");
  // 不用花哨颜色：文件中所有十六进制色值必须落在灰阶 / 主色 / 白底集合内。
  const allowedColors = new Set(["#f8f9fa", "#f4f5f7", "#eef1f4", "#e3e5e8", "#c9cdd3", "#8a94a0", "#737780", "#515862", "#3a3f47", "#252525", "#276d62", "#205b52", "#edf4f1", "#fff"]);
  const usedColors = [...tokensCss.matchAll(/#[0-9a-fA-F]{3,6}\b/g)].map(match => match[0].toLowerCase());
  assert.ok(usedColors.length > 0, "应有用色");
  assert.deepEqual([...new Set(usedColors)].filter(color => !allowedColors.has(color)), [], "色值超出灰阶/主色/白底集合");
});

test("tokens：三档响应式断点与共享组件样式齐全", () => {
  assert.ok(tokensCss.includes("@media(max-width:1279px)"), "应有 768–1280 档媒体查询");
  assert.ok(tokensCss.includes("@media(max-width:767px)"), "应有 <768 档媒体查询");
  assert.ok(tokensCss.includes(".ds-stat-strip{grid-template-columns:repeat(5,minmax(0,1fr))"), "宽屏统计卡片应为五列");
  assert.ok(tokensCss.includes(".ds-stat-strip{grid-template-columns:repeat(3,minmax(0,1fr))"), "中屏统计卡片应为三列");
  assert.ok(tokensCss.includes(".ds-stat-strip{grid-template-columns:1fr"), "窄屏统计卡片应纵向堆叠");
  for (const cls of [".ds-page-header", ".ds-page-subtitle", ".ds-stat-strip", ".ds-section-card", ".ds-section-card-head"]) {
    assert.ok(tokensCss.includes(cls), `缺少组件样式 ${cls}`);
  }
  assert.ok(tokensCss.includes("var(--space-5)") && tokensCss.includes("var(--radius-panel)"), "组件样式应走 tokens 变量");
});

test("dsPageHeader：标题 + 副标题 + 操作区，副标题为空时不渲染", () => {
  const html = dsPageHeader("工作台", "研发组", '<a class="btn">新建训练</a>');
  assert.ok(html.includes('<div class="ds-page-header">'));
  assert.ok(html.includes("<h1>工作台</h1>"));
  assert.ok(html.includes('<p class="ds-page-subtitle">研发组</p>'));
  assert.ok(html.includes("新建训练"));
  const noSub = dsPageHeader("工作台", "", "");
  assert.ok(!noSub.includes("ds-page-subtitle"), "副标题为空时不应渲染副标题元素");
  const escaped = dsPageHeader("<b>标题</b>", "<script>x</script>", "");
  assert.ok(escaped.includes("&lt;b&gt;标题&lt;/b&gt;") && escaped.includes("&lt;script&gt;"));
  assert.ok(!escaped.includes("<script>x</script>"));
});

test("statStrip：链接与高亮口径与旧 .console-summary 一致", () => {
  const items = [["训练项目", 1, "/projects", false], ["运行中训练", 2, "/runs?status=running", true], ["排队中训练", 0, "/runs?status=queued", true], ["已完成训练", null, "/runs?status=succeeded", false]];
  const html = statStrip(items);
  assert.ok(html.includes('<section class="ds-stat-strip ds-stat-strip--n4">'), "四项应带列数修饰类（56-2）");
  assert.ok(html.includes('href="#/runs?status=running" class="is-active"'), "运行中数量大于 0 应高亮");
  assert.ok(!html.includes('href="#/runs?status=queued" class="is-active"'), "排队为 0 不应高亮");
  assert.ok(html.includes("<strong>—</strong>"), "数量为 null 应显示“—”");
  assert.ok(html.includes("<span>训练项目</span><strong>1</strong>"));
  const escaped = statStrip([["<b>甲</b>", 3, "/x?a=1&b=2", false]]);
  assert.ok(escaped.includes("&lt;b&gt;甲&lt;/b&gt;") && escaped.includes("/x?a=1&amp;b=2"));
  assert.equal(statStrip([]), '<section class="ds-stat-strip"></section>');
});

test("sectionCard：标题行 + 内容，标题与操作区均可为空", () => {
  const html = sectionCard("近期操作", "<p>内容</p>", '<a class="btn">全部</a>');
  assert.ok(html.includes('<section class="card ds-section-card">'));
  assert.ok(html.includes("<h2>近期操作</h2>") && html.includes("<p>内容</p>") && html.includes("全部"));
  const bare = sectionCard("", "<p>内容</p>");
  assert.ok(!bare.includes("ds-section-card-head"), "无标题无操作区时不应渲染标题行");
  const escaped = sectionCard("<b>标题</b>", "<p>内容</p>");
  assert.ok(escaped.includes("&lt;b&gt;标题&lt;/b&gt;"));
});

test("总览页：页头与统计卡片走新组件，旧口径不变", () => {
  const html = renderHome({ ...base, data: { counts: { projects: 1, active: 2, queued: 0, succeeded: 3, datasets: 4 },
    recent_jobs: [], activity: [], pending_items: [{ label: "待审核邀请", count: 2, href: "/admin/users" }] } });
  assert.ok(html.includes('<div class="ds-page-header">'), "总览页头应走 dsPageHeader");
  assert.ok(html.includes('<p class="ds-page-subtitle">研发组</p>'), "副标题应为当前空间名");
  assert.ok(html.includes('<section class="ds-dash-hero"'), "统计指标应走 58-2 的 hero 带（不再是 statStrip 卡片行）");
  assert.ok(!html.includes('<section class="console-summary"'), "总览页不再用旧 .console-summary");
  assert.ok(html.includes('href="#/runs?status=running"') && html.includes("is-active"), "运行中高亮口径不变");
  assert.ok(html.includes("待审核邀请") && html.includes("<strong>2</strong>"), "待处理事项改走 58-2 的细长提示条");
  assert.ok(html.includes("最近训练") && html.includes("快捷入口") && html.includes("近期操作"), "58-2 起其余区块改为 主栏/侧栏仪表盘布局");
  assert.ok(!html.includes("undefined") && !html.includes("NaN"));
});

test("侧边栏与旧 pageHeader 不动", () => {
  const html = shell("/home", "<p>内容</p>", "工作台", { name: "甲", role: "成员" }, {});
  assert.ok(html.includes('class="sidebar"') && html.includes("概览") && html.includes("工作台"));
  assert.ok(!html.includes("ds-"), "shell 不应出现新组件 class");
  const head = pageHeader("工作台", "", "");
  assert.ok(head.includes('<div class="page-heading"><h1>工作台</h1>'), "旧 pageHeader 结构不变");
  assert.ok(!head.includes("ds-page-subtitle"), "旧 pageHeader 不渲染副标题");
});
