// Stage 58-6 注册登录页再打磨（56-4 版基础上再推一档）：
// 表单区改走灰底白卡（.auth-main 走 --gray-100 画布，.auth-box 成带边框
// 的白卡），品牌区底部能力行改为三行能力清单，kicker 改柔和底色小标签，
// 品牌标识改圆形，品牌区收窄到 38%、表单区放宽，切换链接上方加分隔线；
// 全部规则挂在 .auth-layout-v2 下，只作用于 live 页，旧演示原型
// （frontend/js/）共用 styles/auth.css 但不带 v2 类名、版式原样不动；
// 字段、校验、data-form 与切换链接口径全部不变；侧边栏不动。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { renderAuth } from "../live/pages/auth.js";
import { ASSET_VERSION } from "../live/ui/version.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const authCss = readFileSync(join(root, "styles", "auth.css"), "utf8");
const demoAuthJs = readFileSync(join(root, "js", "pages", "auth.js"), "utf8");
const section = authCss.slice(authCss.indexOf("Stage 58-6"));
const XSS = "<script>alert(1)</script>";

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("版式：根节点带 v2 作用域，表单区为灰底白卡，品牌区收窄到 38%", () => {
  const html = check(renderAuth({ initialized: true }), "登录");
  assert.ok(html.includes('<div class="auth-layout auth-layout-v2">'), "live 页根节点应带 auth-layout-v2");
  assert.ok(section.includes(".auth-layout-v2 { grid-template-columns: minmax(360px, 38%) minmax(0, 1fr); }"), "品牌区应收窄到 38%、表单区放宽");
  assert.ok(section.includes(".auth-layout-v2 .auth-main { background: var(--gray-100); }"), "表单区画布应走灰底");
  assert.ok(section.includes(".auth-layout-v2 .auth-box { width: min(100%, 420px); background: #fff; border: 1px solid var(--line); border-radius: var(--radius-panel); padding: 32px 32px 28px; }"), "表单盒应成带边框的白卡");
  assert.ok(section.includes(".auth-layout-v2 .auth-intro { margin-bottom: 24px; }"), "引导文案底部间距应收紧");
  assert.ok(section.includes(".auth-layout-v2 .auth-form { gap: 16px; }"), "表单字段间距应收紧");
});

test("能力清单：品牌区底部为三行清单，旧单行能力行不再渲染", () => {
  const html = check(renderAuth({ initialized: true }), "登录");
  assert.ok(html.includes('<ul class="auth-capabilities">'), "品牌区底部应为能力清单");
  assert.ok(html.includes("<strong>数据集</strong><span>版本管理与样本浏览</span>"), "清单应有数据集一行");
  assert.ok(html.includes("<strong>模型</strong><span>版本、评估与在线服务</span>"), "清单应有模型一行");
  assert.ok(html.includes("<strong>训练</strong><span>作业编排与节点调度</span>"), "清单应有训练一行");
  assert.ok(!html.includes("auth-aside-foot"), "live 页不应再渲染旧的单行能力行");
  assert.ok(section.includes(".auth-capabilities li + li { border-top: 1px solid rgba(255, 255, 255, .14); }"), "清单行间应有细线分隔");
  assert.ok(section.includes('.auth-capabilities strong { font-size: 14px; font-weight: 600; color: #fff; }'), "清单标签应加粗、白色");
  assert.ok(section.includes(".auth-capabilities span { font-size: 14px; color: #b2bdc4; }"), "清单说明应为弱化色");
});

test("kicker 与品牌标识：kicker 改柔和底色小标签，品牌标识改圆形", () => {
  const html = check(renderAuth({ initialized: true }), "登录");
  assert.ok(html.includes('<span class="auth-kicker">欢迎回来</span>'), "kicker 文案口径不变");
  assert.ok(section.includes(".auth-layout-v2 .auth-kicker { display: inline-block; padding: 3px 10px; border-radius: 999px; background: var(--accent-soft); color: var(--accent-dark); font-size: 14px; }"), "kicker 应为柔和底色小标签");
  assert.ok(section.includes(".auth-layout-v2 .auth-brand-mark { border-radius: 50%; }"), "品牌标识应改为圆形");
});

test("切换链接：上方加分隔线，竖线分隔与链接口径不变", () => {
  const login = check(renderAuth({ initialized: true, invitations_enabled: true }), "登录");
  assert.ok(login.includes('href="#/login"') && login.includes('href="#/reset-password"') && login.includes('href="#/register"'), "登录页应有账号登录、忘记密码与注册三链");
  assert.ok(section.includes(".auth-layout-v2 .auth-switch { margin-top: 24px; padding-top: 20px; border-top: 1px solid var(--line); }"), "切换链接上方应有分隔线");
  assert.ok(authCss.includes(".auth-switch a + a { border-left: 1px solid var(--line); }"), "链接之间竖线分隔口径不变");
});

test("五态与字段口径不变：五态 data-form、字段与校验属性齐全", () => {
  const login = check(renderAuth({ initialized: true }), "登录");
  assert.ok(login.includes('data-form="login"') && login.includes('name="account"') && login.includes('name="password"'));
  const register = check(renderAuth({ initialized: true, registration: true, invitations_enabled: true, self_registration_enabled: true }), "注册");
  assert.ok(register.includes('data-form="register"') && register.includes('name="invitation"') && register.includes('name="display_name"'));
  const reset = check(renderAuth({ initialized: true, reset: true }), "重置");
  assert.ok(reset.includes('data-form="reset-password"') && reset.includes('name="code"') && reset.includes('minlength="8"'));
  const setup = check(renderAuth({ initialized: false, enabled: true }), "首次设置");
  assert.ok(setup.includes('data-form="setup"') && setup.includes('name="workspace_name"') && setup.includes('value="admin"'));
  assert.ok(login.includes('<button class="btn btn-primary auth-submit" type="submit">登录<svg'), "主按钮满宽居中 CTA 口径不变");
});

test("移动端：800px 以下卡片内边距收紧，品牌区仍收起", () => {
  assert.ok(authCss.includes("@media(max-width:800px){.auth-layout{grid-template-columns:1fr}.auth-aside{display:none}"), "窄屏应收起品牌区");
  assert.ok(section.includes("@media(max-width:800px){.auth-layout-v2 .auth-main{padding:64px 20px 48px}.auth-layout-v2 .auth-box{padding:24px 20px}}"), "窄屏卡片内边距应收紧");
  assert.ok(authCss.includes(".auth-box{width:min(100%,400px)}"), "非 v2 的表单盒限宽 400px 口径不变");
});

test("演示原型不受影响：仍用旧版式，不带 v2 类名", () => {
  assert.ok(demoAuthJs.includes("auth-aside-foot"), "演示原型仍用旧的单行能力行");
  assert.ok(!demoAuthJs.includes("auth-layout-v2") && !demoAuthJs.includes("auth-capabilities"), "演示原型不应带 v2 类名与能力清单");
});

test("对抗数据：平台名、邀请码与错误提示均转义，超长平台名不崩溃", () => {
  const html = check(renderAuth({ initialized: true, platform_name: XSS, error: XSS }), "对抗数据");
  assert.ok(html.includes("&lt;script&gt;") && !html.includes("<script>alert"), "平台名与错误提示均应转义");
  const long = check(renderAuth({ initialized: true, registration: true, invitations_enabled: true, invitation: "x".repeat(200), platform_name: "平".repeat(100) }), "超长输入");
  assert.ok(long.includes("x".repeat(200)), "超长邀请码应原样回填");
  assert.ok(long.includes('<ul class="auth-capabilities">'), "超长输入下能力清单仍应渲染");
});

test("色值克制：58-6 一节不引入新色值，styles 层字号不小于 14px", () => {
  const hexes = [...new Set([...section.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map(match => match[0].toLowerCase()))];
  const allowed = ["#fff", "#b2bdc4"];
  for (const hex of hexes) assert.ok(allowed.includes(hex), `58-6 一节不应出现新色值 ${hex}`);
  assert.ok(!section.includes("!important"), "58-6 一节不应使用 !important");
  const sizes = [...section.matchAll(/(?:font-size:\s*|font:\s*)([\d.]+)px/g)].map(match => Number(match[1]));
  assert.ok(sizes.every(size => size >= 14), "58-6 一节不应出现小于 14px 的字号");
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage57-10", () => {
  assert.equal(ASSET_VERSION, "stage57-10");
});
