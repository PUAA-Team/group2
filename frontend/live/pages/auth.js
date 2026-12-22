import { e, icon, input } from "../components.js?v=stage22a-sample-scroll-2";

const accountAttrs = 'required maxlength="64" autocomplete="username" pattern="[a-zA-Z0-9][a-zA-Z0-9_.\\-]{2,63}"';
const flow = [["data", "准备数据"], ["training", "运行训练"], ["models", "评估模型"], ["service", "发布服务"]];
const brand = (name, mobile = false) => `<div class="${mobile ? "auth-mobile-brand" : "auth-brand"}"><span class="auth-brand-mark">${icon("layers", 20)}</span><span>${e(name)}</span></div>`;

function passwordInput(label, name, attrs) {
  const id = `live-${name}`;
  return `<div class="field"><label for="${id}">${e(label)}</label><div class="password-wrap"><input id="${id}" class="input" name="${e(name)}" type="password" ${attrs} /><button class="password-toggle" type="button" data-action="toggle-password" data-password-target="${id}" aria-controls="${id}" aria-label="显示密码" aria-pressed="false" title="显示密码">${icon("eye", 17)}</button></div></div>`;
}

export function renderAuth({ initialized = true, enabled = false, registration = false, reset = false, invitation = "", invitations_enabled = false, self_registration_enabled = false, joining = false, platform_name = "模训平台" } = {}, error = "") {
  const setup = !initialized && enabled;
  const locked = !initialized && !enabled;
  const register = initialized && registration;
  const canRegister = invitations_enabled || self_registration_enabled;
  const title = setup ? "设置管理员" : register ? (self_registration_enabled ? "注册账号" : "邀请注册") : reset ? "重置密码" : "登录工作空间";
  const loginTab = !register && !reset;
  return `<div class="auth-layout"><aside class="auth-aside" aria-label="平台介绍">
    ${brand(platform_name)}
    <div class="auth-aside-content"><span class="auth-kicker">模型研发控制台</span><p class="auth-hero">从数据到模型</p>
      <ol class="auth-flow" aria-label="工作流程">${flow.map(([symbol, label], i) => `<li><span class="auth-flow-index" aria-hidden="true">0${i + 1}</span><span class="auth-flow-symbol">${icon(symbol, 21)}</span><strong>${label}</strong></li>`).join("")}</ol>
    </div>
    <div class="auth-aside-foot"><span></span>数据 · 实验 · 服务</div></aside>
    <main class="auth-main">${brand(platform_name, true)}<div class="auth-box">
    ${initialized && canRegister ? `<nav class="auth-tabs" aria-label="账号操作"><a href="#/login"${loginTab ? ' aria-current="page"' : ""}>登录</a><a href="#/register"${register ? ' aria-current="page"' : ""}>${self_registration_enabled ? "注册" : "邀请注册"}</a></nav>` : ""}
    <header class="auth-intro"><h1>${title}</h1></header>
    <div data-auth-error class="notice notice-danger" role="alert" ${error ? "" : "hidden"}>${e(error)}</div>
    ${joining && initialized && !reset ? `<div class="notice">你正在通过邀请链接加入工作空间，${register ? "注册" : "登录"}后将继续。</div>` : ""}
    ${locked || register && !canRegister ? `<div class="notice">${locked ? "请联系管理员完成初始化" : "注册已关闭"}</div>` : reset ? `<form class="auth-form" data-form="reset-password">
      ${input("账号", "account", "", accountAttrs)}
      ${input("重置码（8 位，管理员签发，15 分钟内有效）", "code", "", 'required minlength="8" maxlength="8" autocomplete="off"')}
      ${passwordInput("新密码（至少 12 位）", "password", 'required minlength="12" maxlength="256" autocomplete="new-password"')}
      ${passwordInput("确认新密码", "confirm", 'required minlength="12" maxlength="256" autocomplete="new-password"')}
      <button class="btn btn-primary auth-submit" type="submit">重置密码${icon("arrow", 16)}</button></form>` : `<form class="auth-form" data-form="${setup ? "setup" : register ? "register" : "login"}">
      ${register && (invitations_enabled || invitation) ? input(self_registration_enabled ? "邀请码（选填）" : "邀请码", "invitation", invitation, `${self_registration_enabled ? "" : "required "}minlength="20" maxlength="200" autocomplete="off"`) : ""}
      ${input("账号", "account", setup ? "admin" : "", accountAttrs)}
      ${setup || register ? input("姓名", "display_name", "", 'required maxlength="100" autocomplete="name"') : ""}${setup ? input("工作空间名称", "workspace_name", "研发工作空间", 'required maxlength="100"') : ""}
      ${passwordInput(setup || register ? "密码（至少 12 位）" : "密码", "password", `required maxlength="256" ${setup || register ? 'minlength="12"' : ""} autocomplete="${setup || register ? "new-password" : "current-password"}"`)}
      ${setup || register ? passwordInput("确认密码", "confirm", 'required minlength="12" maxlength="256" autocomplete="new-password"') : ""}
      <button class="btn btn-primary auth-submit" type="submit">${setup ? "创建并进入" : register ? "注册并进入" : "登录"}${icon("arrow", 16)}</button></form>`}${initialized ? `<nav class="auth-switch" aria-label="登录帮助">${!loginTab ? '<a href="#/login">返回登录</a>' : '<a href="#/reset-password">忘记密码？</a>'}</nav>` : ""}</div></main></div>`;
}
