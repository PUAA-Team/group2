import test from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { ASSET_VERSION } from "../live/ui/version.js";
import { NAV_GROUPS, ADMIN_NAV, badge, breadcrumb, hasBreadcrumb, icon, shell } from "../live/ui/ui.js";
import { table, raw, e } from "../live/components.js";
import { renderDialog } from "../live/dialogs.js";

const liveDir = join(dirname(fileURLToPath(import.meta.url)), "..", "live");
function liveFiles(dir = liveDir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap(entry =>
    entry.isDirectory() ? liveFiles(join(dir, entry.name)) : [join(dir, entry.name)]);
}
const sources = liveFiles().filter(file => file.endsWith(".js") || file.endsWith(".html"));

test("live/ 内所有 ?v= 与 ui/version.js 的单一构建常量一致", () => {
  assert.match(ASSET_VERSION, /^[a-z0-9][a-z0-9._-]*$/);
  const versions = new Map();
  for (const file of sources) {
    for (const match of readFileSync(file, "utf8").matchAll(/\?v=([A-Za-z0-9._-]+)/g)) {
      versions.set(match[1], [...(versions.get(match[1]) || []), file]);
    }
  }
  assert.deepEqual([...versions.keys()], [ASSET_VERSION], "存在与 ASSET_VERSION 不一致的缓存版本标识");
});

test("live/ 不再引用原型目录 ../js/ 与 design-review/", () => {
  const offenders = sources.filter(file => {
    const text = readFileSync(file, "utf8");
    return text.includes("../js/") || text.includes("design-review");
  });
  assert.deepEqual(offenders, []);
});

test("table() 默认转义单元格，raw() 标记受信任片段", () => {
  const escaped = table(["名称"], [["<script>alert(1)</script>"]]);
  assert.ok(escaped.includes("&lt;script&gt;alert(1)&lt;/script&gt;"));
  assert.ok(!escaped.includes("<script>alert(1)</script>"));
  const trusted = table(["状态"], [[raw(badge("运行中"))]]);
  assert.ok(trusted.includes('class="badge badge-info"'));
  assert.ok(trusted.includes("运行中"));
  const mixed = table(["名称", "数量"], [[raw(e("<b>甲</b>")), 3]]);
  assert.ok(mixed.includes("&lt;b&gt;甲&lt;/b&gt;"));
  assert.ok(mixed.includes("<td>3</td>"));
  assert.ok(!mixed.includes("&amp;lt;b&gt;"));
  const headed = table(["<b>标题</b>"], [["x"]]);
  assert.ok(headed.includes("&lt;b&gt;标题&lt;/b&gt;"));
});

test("ui/ 原语从 live/ui 导出，shell 渲染导航", () => {
  assert.ok(Array.isArray(NAV_GROUPS) && NAV_GROUPS.length > 0);
  assert.ok(Array.isArray(ADMIN_NAV) && ADMIN_NAV.length > 0);
  assert.ok(icon("home").includes("<svg"));
  assert.ok(badge("运行中").includes("badge-info"));
  const html = shell("/home", "<p>内容</p>", "工作台", { name: "甲", role: "成员" }, {});
  assert.ok(html.includes("概览") && html.includes("工作台"));
});

test("深色模式开关和登录页例外由实际入口提供", () => {
  const html = shell("/home", "<p>内容</p>", "工作台", { name: "甲", role: "成员" }, { theme: "dark" });
  const button = html.indexOf('class="icon-button topbar-theme"');
  assert.ok(html.indexOf('<span class="product-name">AI 开发控制台</span>') < button);
  assert.ok(button < html.indexOf('<div class="topbar-right">'));
  assert.match(html, /class="icon-button topbar-theme"[^>]*data-action="toggle-theme"[^>]*data-theme-mode="dark"[^>]*aria-label="深色模式，点击切换主题"/);
  assert.ok(html.includes(icon("moon", 17)) && !html.includes("sidebar-theme"));
  assert.ok(shell("/home", "<p>内容</p>", "工作台", { name: "甲", role: "成员" }, { theme: "light" }).includes(icon("sun", 17)));
  assert.ok(shell("/home", "<p>内容</p>", "工作台", { name: "甲", role: "成员" }, { theme: "system" }).includes(icon("contrast", 17)));
  const vueShell = readFileSync(join(liveDir, "..", "web", "src", "components", "AppShell.vue"), "utf8");
  assert.match(vueShell, /<span class="product-name">AI 开发控制台<\/span>[\s\S]*class="icon-button topbar-theme"[\s\S]*@click="toggleTheme"/);
  assert.doesNotMatch(vueShell, /sidebar-theme/);
  const app = readFileSync(join(liveDir, "..", "web", "src", "App.vue"), "utf8");
  assert.match(app, /classList\.toggle\("auth-route", !active\)/);
  const dark = readFileSync(join(liveDir, "..", "styles", "dark.css"), "utf8");
  assert.match(dark, /html\[data-theme="dark"\]:not\(\.auth-route\)/);
  assert.match(dark, /\.topbar \{ background: #22252b; color: #e7eaee; \}/);
  assert.match(dark, /:is\(\.input,\.select,\.textarea\):not\(\.live-workspace-select\)\s*\{[^}]*background-color:\s*var\(--surface-input\)/);
  assert.doesNotMatch(dark, /:is\(\.input,\.select,\.textarea\):not\(\.live-workspace-select\)\s*\{[^}]*background:\s*var\(--surface-input\)/);
  assert.match(dark, /\.topbar \.live-workspace-select\s*\{[^}]*background-color:\s*var\(--surface-input\)[^}]*color:\s*var\(--ink\)/);
});

test("登录后顶栏不显示环境标签，退出操作使用明确文字", () => {
  const html = shell("/home", "<p>内容</p>", "工作台", { name: "甲", role: "成员" }, { environmentLabel: "本机环境" });
  assert.doesNotMatch(html, /environment-badge|本机环境|服务器环境/);
  assert.match(html, /class="icon-button topbar-logout"[^>]*data-action="logout">退出登录<\/button>/);

  const vueShell = readFileSync(join(liveDir, "..", "web", "src", "components", "AppShell.vue"), "utf8");
  assert.doesNotMatch(vueShell, /environmentLabel|environment-badge|本机环境|服务器环境/);
  assert.match(vueShell, /class="icon-button topbar-logout"/);
  assert.match(vueShell, />退出登录<\/button>/);
});

test("页面面包屑复用统一结构和间距配置，框架不会重复生成", () => {
  const custom = breadcrumb([["数据集", "/datasets"], ["导入数据集"]]);
  assert.equal(custom, '<nav class="console-crumb" aria-label="面包屑"><a href="#/datasets">数据集</a><span aria-hidden="true">/</span><span aria-current="page">导入数据集</span></nav>');
  assert.equal(hasBreadcrumb(` ${custom}`), true);
  assert.equal(hasBreadcrumb("<h1>数据集</h1>"), false);

  const customPage = shell("/datasets/new", custom + "<h1>导入数据集</h1>", "导入数据集", { name: "甲", role: "成员" }, {});
  assert.equal((customPage.match(/class="console-crumb"/g) || []).length, 1);
  const generatedPage = shell("/datasets", "<h1>数据集</h1>", "数据集", { name: "甲", role: "成员" }, {});
  assert.equal((generatedPage.match(/class="console-crumb"/g) || []).length, 1);
  assert.ok(generatedPage.includes('<a href="#/home">研发空间</a>'));

  const escaped = breadcrumb([["数据集", "/datasets"], ['<img onerror="x">']]);
  assert.ok(escaped.includes("&lt;img onerror=&quot;x&quot;&gt;"));
});

test("对话框路由表覆盖各模块 kind，未知 kind 不抛错", () => {
  const ctx = { data: {}, groups: [], workspaces: [], templates: [], session: { user: { is_admin: false } } };
  assert.equal(renderDialog({ kind: "project-new", item: {} }, ctx).includes("新建项目"), true);
  assert.equal(renderDialog({ kind: "project-archive", item: { name: "甲", archived: false } }, ctx).includes("归档项目"), true);
  assert.equal(renderDialog({ kind: "gov-archive", item: { name: "甲", archived: false } }, ctx).includes("归档资产"), true);
  assert.equal(renderDialog({ kind: "job-stop", item: { name: "甲", status: "running" } }, ctx).includes("停止任务"), true);
  assert.equal(renderDialog({ kind: "data-cancel", item: { name: "甲", status: "queued" } }, ctx).includes("取消数据处理"), true);
  assert.equal(renderDialog({ kind: "keys-expiry", item: { name: "甲", expires_at: "2027-01-01T00:00:00.000Z" } }, ctx).includes("调整有效期"), true);
  assert.ok(renderDialog({ kind: "not-a-dialog", item: {} }, ctx).includes('id="live-modal"'));
  assert.ok(renderDialog({ kind: "not-a-dialog", item: {} }, ctx).includes('<h2 id="live-dialog-title"></h2>'));
});
