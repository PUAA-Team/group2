// Stage 56-4 登录/注册页重做（Smith 2026-11-30：按钮太丑，要高级一点）：
// 主按钮改满宽居中 CTA（48px、字重 600，不再左右撑开），悬停克制阴影、
// 按压下沉、键盘焦点环、提交加载态（禁用 + 转圈，箭头图标失败恢复后仍在）；
// 输入框与按钮同高、聚焦环与主色一致，标签 14px 加粗；表单区加 kicker +
// 说明文案，品牌区加 eyebrow、分隔线、副文案与底部能力行；切换链接加
// 竖线分隔；五态共用同一版式，字段与校验口径不变；侧边栏不动。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { renderAuth } from "../live/pages/auth.js";
import { ASSET_VERSION } from "../live/ui/version.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const authCss = readFileSync(join(root, "styles", "auth.css"), "utf8");
const baseCss = readFileSync(join(root, "styles", "base.css"), "utf8");
const eventsJs = readFileSync(join(root, "live", "events.js"), "utf8");
const XSS = "<script>alert(1)</script>";

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("五态引导文案：登录/注册/设置/重置/未初始化各有 kicker、标题与说明", () => {
  const login = check(renderAuth({ initialized: true }), "登录");
  assert.ok(login.includes('<span class="auth-kicker">欢迎回来</span>'), "登录应有 kicker");
  assert.ok(login.includes("<h2>登录工作空间</h2>"), "登录标题应为登录工作空间");
  assert.ok(login.includes("登录后继续管理你的数据集、模型与训练任务。"), "登录应有说明文案");
  const register = check(renderAuth({ initialized: true, registration: true, self_registration_enabled: true }), "注册");
  assert.ok(register.includes('<span class="auth-kicker">加入工作空间</span>') && register.includes("<h2>注册账号</h2>"));
  assert.ok(register.includes("注册账号，开始使用工作空间。"));
  const invite = check(renderAuth({ initialized: true, registration: true, invitations_enabled: true }), "邀请注册");
  assert.ok(invite.includes("<h2>邀请注册</h2>"), "仅邀请注册时标题应为邀请注册");
  const setup = check(renderAuth({ initialized: false, enabled: true }), "首次设置");
  assert.ok(setup.includes('<span class="auth-kicker">首次设置</span>') && setup.includes("<h2>设置管理员</h2>"));
  assert.ok(setup.includes("创建管理员账号与第一个工作空间。"));
  const reset = check(renderAuth({ initialized: true, reset: true }), "重置密码");
  assert.ok(reset.includes('<span class="auth-kicker">找回账号</span>') && reset.includes("<h2>重置密码</h2>"));
  assert.ok(reset.includes("输入管理员签发的 8 位重置码，设置新密码。"));
  const locked = check(renderAuth({ initialized: false, enabled: false }), "未初始化");
  assert.ok(locked.includes("请联系管理员完成初始化") && locked.includes("平台尚未完成初始化，请联系管理员。"));
  const closed = check(renderAuth({ initialized: true, registration: true, invitations_enabled: false }), "注册已关闭");
  assert.ok(closed.includes("注册已关闭") && closed.includes("注册已关闭，请联系管理员。"));
  assert.ok(!closed.includes('data-form="register"'), "注册关闭时不应渲染注册表单");
});

test("表单口径不变：五态的 data-form、字段与校验属性齐全", () => {
  const login = renderAuth({ initialized: true });
  assert.ok(login.includes('data-form="login"') && login.includes('name="account"') && login.includes('name="password"'));
  assert.ok(login.includes('href="#/reset-password"') && login.includes("忘记密码"));
  assert.ok(login.includes('href="#/register"') === false, "未开启注册时不应出现注册入口");
  const register = renderAuth({ initialized: true, registration: true, invitations_enabled: true, self_registration_enabled: true });
  assert.ok(register.includes('data-form="register"') && register.includes('name="invitation"') && register.includes('name="display_name"'));
  assert.ok(register.includes('minlength="12"'), "注册密码仍要求至少 12 位");
  const reset = renderAuth({ initialized: true, reset: true });
  assert.ok(reset.includes('data-form="reset-password"') && reset.includes('name="code"') && reset.includes('minlength="8"'));
  assert.ok(!reset.includes('href="#/reset-password"'), "重置页不应再出现忘记密码入口");
  const setup = renderAuth({ initialized: false, enabled: true });
  assert.ok(setup.includes('data-form="setup"') && setup.includes('name="workspace_name"') && setup.includes('value="admin"'), "首次设置应预填 admin 账号与工作空间名称字段");
});

test("主按钮：满宽居中 CTA，48px、字重 600，不再左右撑开", () => {
  const login = renderAuth({ initialized: true });
  assert.ok(login.includes('<button class="btn btn-primary auth-submit" type="submit">登录<svg'), "登录按钮应保留箭头图标");
  assert.ok(renderAuth({ initialized: true, reset: true }).includes('>重置密码<svg'), "重置按钮同样带箭头");
  const section = authCss.slice(authCss.indexOf("Stage 56-4"));
  assert.ok(section.includes(".auth-submit { width: 100%; min-height: 48px;"), "主按钮应满宽、48px 高");
  assert.ok(section.includes("justify-content: center; gap: 8px;"), "文案与箭头应一组居中，不再左右撑开");
  assert.ok(section.includes("font-size: 15px; font-weight: 600;"), "主按钮字号 15px、字重 600");
  assert.ok(section.includes("border-radius: var(--radius-control);"), "圆角应走基座控制圆角");
});

test("按钮三态：悬停克制阴影、按压下沉、键盘焦点环、加载态转圈", () => {
  const section = authCss.slice(authCss.indexOf("Stage 56-4"));
  assert.ok(section.includes(".auth-submit:hover { box-shadow: var(--shadow-sm); }"), "悬停只给克制阴影");
  assert.ok(section.includes(".auth-submit:active { transform: translateY(1px); box-shadow: none; }"), "按压应下沉 1px");
  assert.ok(section.includes(".auth-submit:disabled { opacity: .8; cursor: wait; }"), "加载态不应漂白到看不清");
  assert.ok(section.includes(".auth-submit:disabled::after"), "加载态应有转圈元素");
  assert.ok(section.includes("animation: auth-spin .7s linear infinite;"), "转圈应为线性无限旋转");
  assert.ok(authCss.includes("@keyframes auth-spin { to { transform: rotate(360deg); } }"), "应定义 auth-spin 关键帧");
  assert.ok(baseCss.includes(".btn-primary:active { background: var(--blue-dark); border-color: var(--blue-dark); transform: translateY(1px); }"), "全局主按钮同样应有按压态");
  assert.ok(baseCss.includes(".btn:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }"), "全站按钮应有键盘焦点环");
});

test("提交加载态：箭头图标在失败恢复后仍在，不再被 textContent 抹掉", () => {
  assert.ok(eventsJs.includes('const caption = submit.innerHTML; submit.innerHTML = "正在保存…";'), "提交文案应用 innerHTML 存取");
  assert.ok(eventsJs.includes("submit.innerHTML = caption;"), "恢复时应用 innerHTML 还原");
  assert.ok(!eventsJs.includes('submit.textContent = "正在保存…"') && !eventsJs.includes("submit.textContent = caption;"), "不应再用 textContent 存取提交按钮文案");
});

test("输入框与标签：与按钮同高 48px，聚焦环与主色一致，标签加粗", () => {
  const section = authCss.slice(authCss.indexOf("Stage 56-4"));
  assert.ok(section.includes(".auth-form .input { min-height: 48px; }"), "输入框应与按钮同高");
  assert.ok(section.includes(".auth-form .field label { font-size: 14px; font-weight: 600;"), "标签应加粗（字号仍为 14px，styles/ 层不小于 14px）");
  assert.ok(authCss.includes("box-shadow: 0 0 0 3px rgba(39,109,98,.15); outline: none;"), "聚焦环应为主色柔和环，不再是几乎看不见的浅色 outline");
  assert.ok(authCss.includes(".password-toggle:hover { background: #f4f5f7;"), "密码可见切换悬停应有浅底色");
});

test("品牌区：eyebrow、分隔线、副文案与底部能力清单齐全", () => {
  const html = renderAuth({ initialized: true });
  assert.ok(html.includes('<span class="auth-eyebrow">MODEL TRAINING PLATFORM</span>'), "品牌区应有 eyebrow");
  assert.ok(html.includes('<div class="auth-rule"></div>'), "标题下应有分隔线");
  assert.ok(html.includes("在同一个工作空间里管理数据集、模型与训练任务。"), "品牌区应有副文案");
  // Stage 58-6：品牌区底部能力行改为三行能力清单（数据集/模型/训练，
  // 各带一行说明），旧的单行 .auth-aside-foot 不再渲染（演示原型仍用旧口径）。
  assert.ok(html.includes('<ul class="auth-capabilities">'), "品牌区底部应有能力清单");
  assert.ok(html.includes("<strong>数据集</strong><span>版本管理与样本浏览</span>"), "能力清单应有数据集一行");
  assert.ok(html.includes("<strong>模型</strong><span>版本、评估与在线服务</span>"), "能力清单应有模型一行");
  assert.ok(html.includes("<strong>训练</strong><span>作业编排与节点调度</span>"), "能力清单应有训练一行");
  assert.ok(!html.includes("auth-aside-foot"), "live 页不应再渲染旧的单行能力行");
  assert.ok(html.includes('<span class="auth-brand-mark">模</span>'), "品牌标识应保留");
  assert.ok(html.includes("模型研发<br/>工作空间"), "品牌区标题应保留");
});

test("切换链接：登录页三链齐全，链接之间有竖线分隔", () => {
  const login = renderAuth({ initialized: true, invitations_enabled: true });
  assert.ok(login.includes('href="#/login"') && login.includes('href="#/reset-password"') && login.includes('href="#/register"'), "登录页应有账号登录、忘记密码与注册三链");
  const section = authCss.slice(authCss.indexOf("Stage 56-4"));
  assert.ok(section.includes(".auth-switch a + a { border-left: 1px solid var(--line); }"), "链接之间应有竖线分隔");
  assert.ok(section.includes(".auth-switch a { padding: 0 12px; }"), "链接应有横向内边距");
});

test("对抗数据：平台名、邀请码与错误提示均转义，超长平台名不崩溃", () => {
  const html = check(renderAuth({ initialized: true, platform_name: XSS, error: XSS }), "对抗数据");
  assert.ok(html.includes("&lt;script&gt;") && !html.includes("<script>alert"), "平台名与错误提示均应转义");
  const long = check(renderAuth({ initialized: true, registration: true, invitations_enabled: true, invitation: "x".repeat(200), platform_name: "平".repeat(100) }), "超长输入");
  assert.ok(long.includes("x".repeat(200)), "超长邀请码应原样回填");
});

test("移动端：800px 以下收起品牌区、显示移动品牌，表单盒仍限宽 400px", () => {
  assert.ok(authCss.includes("@media(max-width:800px){.auth-layout{grid-template-columns:1fr}.auth-aside{display:none}"), "窄屏应收起品牌区");
  assert.ok(authCss.includes(".auth-mobile-brand{display:flex;"), "窄屏应显示移动品牌");
  assert.ok(authCss.includes(".auth-box{width:min(100%,400px)}"), "表单盒仍应限宽 400px");
});

test("色值克制：auth.css 只用 muted 配色，无新亮色、无 !important", () => {
  const hexes = [...new Set([...authCss.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map(match => match[0].toLowerCase()))];
  const allowed = ["#172433", "#24384d", "#244b76", "#25313a", "#285c98", "#315c8c", "#345d51", "#41464d", "#4a73a0", "#536a7b", "#6e9dcc", "#77818b", "#78818a", "#7b858f", "#819c91", "#8caac9", "#8fa1b5", "#9ca5ad", "#a9bacb", "#b2bdc4", "#c9cdd3", "#c9d4da", "#dfe5eb", "#e2e6ea", "#e2e9e6", "#e4edf7", "#e8ebef", "#f2f5f7", "#f3f7fb", "#f4f5f7", "#f7f8fa", "#fff"];
  for (const hex of hexes) assert.ok(allowed.includes(hex), `不应出现新色值 ${hex}`);
  assert.ok(!authCss.includes("!important"), "不应使用 !important");
  const shadows = [...authCss.matchAll(/box-shadow:([^;}]+);?/g)].map(match => match[1].trim());
  for (const shadow of shadows) assert.ok(shadow.startsWith("var(--shadow") || shadow === "0 0 0 3px rgba(39,109,98,.15)" || shadow === "0 0 0 3px rgba(49,94,114,.13)" || shadow === "none", `阴影应克制：${shadow}`);
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage57-10", () => {
  assert.equal(ASSET_VERSION, "stage57-10");
});
