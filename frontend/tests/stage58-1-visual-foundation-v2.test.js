// Stage 58-1 视觉基座二版：按钮/输入框/表格/徽标/卡片基样式按 56-1 tokens 落地，
// 实改 base.css（全站基础）与 live.css/console.css（56 轮未动过的两个文件），
// 统计条三件套（.console-summary/.live-stat-strip/.ds-stat-strip）统一口径，
// 删 .live-metrics/.live-overview-title/.console-quick/.console-home-bottom
// 死样式与三/四/六列统计条的重复子规则；侧边栏与顶栏不动。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { ASSET_VERSION } from "../live/ui/version.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = rel => readFileSync(join(root, rel), "utf8");
const baseCss = read("styles/base.css");
const liveCss = read("live/live.css");
const consoleCss = read("live/console.css");
const tokensCss = read("live/ui/tokens.css");

// base.css 只被旧演示控制台与 live/Vue 共用：旧控制台不加载 tokens.css，
// 所以 tokens.css 才有的变量（--space-*/--text-*/--gray-*/--accent*）在 base.css
// 里引用时必须带 fallback，否则变量未定义时声明失效；base.css 自身 :root
// 已定义的变量（--line/--blue/--radius-* 等）不需要 fallback。
test("基座变量：base.css 引用 tokens 专属变量时一律带 fallback，旧演示控制台仍可渲染", () => {
  const uses = [...baseCss.matchAll(/var\((--(?:space|text|gray|accent)[a-z0-9-]*)(?:,\s*[^)]+)?\)/g)];
  assert.ok(uses.length > 0, "base.css 应引用 tokens 变量");
  const missing = uses.filter(m => !m[0].includes(","));
  assert.equal(missing.length, 0, `var() 缺 fallback：${missing.map(m => m[0]).join(", ")}`);
});

test("按钮：通栏按钮 36px 高、字重 500，与输入框同高", () => {
  assert.match(baseCss, /\.btn\s*\{[^}]*min-height:\s*36px[^}]*padding:\s*8px 16px[^}]*font-weight:\s*500/s);
  assert.match(baseCss, /\.btn-small\s*\{[^}]*min-height:\s*28px[^}]*padding:\s*4px 10px/s);
  assert.doesNotMatch(baseCss, /min-height:\s*32px/);
  assert.doesNotMatch(baseCss, /padding:\s*5px 14px/);
});

test("输入框：36px 高、内边距 8px 12px，字段标签字重 500", () => {
  assert.match(baseCss, /\.input,\.select,\.textarea\s*\{[^}]*min-height:\s*36px[^}]*padding:\s*8px 12px[^}]*border:\s*1px solid var\(--gray-400, #c9cdd3\)/s);
  assert.match(baseCss, /\.field label,\.field>span:first-child\s*\{[^}]*font-weight:\s*500/s);
});

test("表格：全站行高 44px、表头字重 500 且上下内边距收至 8px", () => {
  assert.match(baseCss, /\.table td\s*\{[^}]*height:\s*44px[^}]*padding:\s*10px 12px/s);
  assert.match(baseCss, /\.table th\s*\{[^}]*font-weight:\s*500[^}]*padding:\s*8px 12px/s);
  assert.doesNotMatch(baseCss, /height:\s*58px/);
  assert.match(liveCss, /\.live-table \.table td\{vertical-align:middle;height:44px\}/);
  // 58-3：作业列表由表格改为行列表，56-3 的页级 44px 表格覆盖规则
  // （.ds-job-list）随表格一并删除；56-5 的资源目录表格规则仍在。
  assert.ok(!tokensCss.includes(".ds-job-list .live-table"), "作业列表不再用表格，旧规则应已删除");
  assert.ok(tokensCss.includes(".ds-resource-table .table td{height:44px}"));
});

test("徽标：改走胶囊形态（浅色底 + 500 字重），表格内仍是 28px 状态圆点", () => {
  assert.match(baseCss, /\.badge\s*\{[^}]*padding:\s*2px 8px[^}]*border-radius:\s*999px[^}]*font-weight:\s*500/s);
  assert.match(baseCss, /\.badge-success\s*\{[^}]*background:\s*var\(--green-light\)/);
  assert.match(baseCss, /\.badge-info\s*\{[^}]*color:\s*#3d718a[^}]*background:/s);
  assert.match(baseCss, /\.badge-warning\s*\{[^}]*background:\s*var\(--amber-light\)/);
  assert.match(baseCss, /\.badge-danger\s*\{[^}]*background:\s*var\(--red-light\)/);
  assert.match(baseCss, /\.badge-muted\s*\{[^}]*background:\s*var\(--gray-200, #eef1f4\)/);
  assert.match(baseCss, /\.table \.badge,\.catalog-grid \.badge,\.resource-card \.badge\s*\{[^}]*width:\s*28px[^}]*height:\s*28px[^}]*padding:\s*0[^}]*background:\s*transparent/s);
  assert.match(baseCss, /\.table \.badge \.status-label[^}]*display:\s*none/s);
});

test("卡片：内边距 20px → 16px，卡头间距同步收至 16px", () => {
  assert.match(baseCss, /\.card\s*\{[^}]*padding:\s*var\(--space-4, 16px\)/);
  assert.match(baseCss, /\.card-header\s*\{[^}]*margin-bottom:\s*var\(--space-4, 16px\)/);
  assert.match(baseCss, /\.chip\s*\{[^}]*border-radius:\s*999px/);
  assert.match(baseCss, /\.progress\s*\{[^}]*height:\s*6px/);
});

test("字号阶梯：标题与正文字号走 tokens 变量（同值，只接变量）", () => {
  assert.match(baseCss, /h1\s*\{\s*font-size:\s*var\(--text-2xl, 22px\)/);
  assert.match(baseCss, /h2\s*\{\s*font-size:\s*var\(--text-lg, 16px\)/);
  assert.match(baseCss, /h3\s*\{\s*font-size:\s*var\(--text-base, 14px\)/);
  // styles/ 层 14px 底线（console.test.js 常驻断言）仍成立：base.css 无 <14px 字号。
  const sizes = [...baseCss.matchAll(/(?:font-size:\s*|font:\s*)([\d.]+)px/g)].map(m => Number(m[1]));
  assert.ok(sizes.every(size => size >= 14), "base.css 存在小字");
});

test("统计条统一：三件套同口径——描边卡片、数字 24px、标签 13px 弱化", () => {
  assert.ok(tokensCss.includes("--text-stat: 24px;"), "--text-stat 应为 24px");
  assert.match(consoleCss, /\.console-summary\{[^}]*padding:20px 0[^}]*border:1px solid var\(--line\)/s);
  assert.match(consoleCss, /\.console-summary strong\{font-size:var\(--text-stat\)/);
  assert.match(consoleCss, /\.console-summary>a>span,\.console-summary>div>span\{font-size:13px;color:var\(--muted\)\}/);
  assert.match(consoleCss, /\.live-stat-strip>div>span\{font-size:13px;color:var\(--muted\)\}/);
  assert.match(tokensCss, /\.ds-stat-strip\{[^}]*padding:20px 0/s);
  assert.match(tokensCss, /\.ds-stat-strip>a>span\{font-size:var\(--text-sm\);color:var\(--muted\)\}/);
  // 窄屏数字 21px（三列条的 22-8 口径不变，四列/总览条同步）。
  assert.ok(consoleCss.includes(".console-summary-three strong{font-size:21px}"));
  assert.ok(consoleCss.includes(".console-summary-four strong{font-size:21px}"));
  assert.ok(tokensCss.includes(".ds-stat-strip strong{font-size:21px}"));
});

test("统计条清理：三/四/六列不再重复基座子规则，只留列数定义", () => {
  for (const mod of ["three", "four", "six"]) {
    assert.ok(consoleCss.includes(`.console-summary-${mod}{grid-template-columns:`), `${mod} 列应保留列数定义`);
  }
  assert.doesNotMatch(consoleCss, /\.console-summary-three>div\{display:flex/);
  assert.doesNotMatch(consoleCss, /\.console-summary-four>div\{display:flex/);
  assert.doesNotMatch(consoleCss, /\.console-summary-six>div\{display:flex/);
  assert.doesNotMatch(consoleCss, /\.console-summary-three strong\{font-size:27px/);
  assert.doesNotMatch(consoleCss, /\.console-summary-four strong\{font-size:27px/);
});

test("死样式清理：无引用的旧规则已删", () => {
  assert.doesNotMatch(liveCss, /\.live-metrics/);
  assert.doesNotMatch(liveCss, /\.live-overview-title/);
  assert.doesNotMatch(consoleCss, /\.console-quick/);
  assert.doesNotMatch(consoleCss, /\.console-home-bottom/);
  // live/ 的 JS 侧同样无任何引用（死样式不是“别处还在用”）。
  const jsFiles = [];
  const walk = dir => {
    for (const item of readdirSync(join(root, dir), { withFileTypes: true })) {
      if (item.isDirectory()) walk(`${dir}/${item.name}`);
      else if (item.name.endsWith(".js")) jsFiles.push(`${dir}/${item.name}`);
    }
  };
  walk("live");
  for (const file of jsFiles) {
    const source = read(file);
    assert.ok(!source.includes("live-metrics") && !source.includes("live-overview-title")
      && !source.includes("console-quick") && !source.includes("console-home-bottom"), `${file} 仍引用已删样式`);
  }
});

test("live.css 密度收紧：空间卡片 80px 高、信息区行内边距 10px", () => {
  assert.match(liveCss, /\.live-space\{[^}]*min-height:80px[^}]*padding:var\(--space-4\)/s);
  assert.match(liveCss, /\.live-info>div\{[^}]*padding:10px 0/s);
  assert.match(liveCss, /\.live-field-grid\{[^}]*gap:var\(--space-4\)/);
});

test("侧边栏与顶栏不动：layout.css 仍走原有侧边栏口径", () => {
  const layoutCss = read("styles/layout.css");
  assert.ok(layoutCss.includes("width: var(--sidebar-width)"), "侧边栏宽度变量应原样保留");
  assert.ok(layoutCss.includes(".sidebar { position: fixed;"), "侧边栏定位应原样保留");
  assert.doesNotMatch(layoutCss, /--text-stat|--space-4/);
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage57-10", () => {
  assert.equal(ASSET_VERSION, "stage57-10");
});
