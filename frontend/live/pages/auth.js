import { e, icon, input } from "../components.js?v=stage57-10";

// Stage 56-4 登录/注册页重做（Smith 2026-11-30：按钮太丑，要高级一点）：
// 五态（登录/注册/邀请注册/重置密码/初始设置）共用同一版式——左侧品牌区
// 加 eyebrow、分隔线、副文案与底部能力行，表单区加 kicker + 说明文案，
// 主按钮改满宽居中 CTA（见 styles/auth.css 的 .auth-submit）；字段、
// 校验属性、表单 data-form 与切换链接口径全部不变，Vue 的 AuthView.vue
// 直接复用同一 renderAuth，同口径生效。
// Stage 58-6 注册登录页再打磨（56-4 版基础上再推一档）：根节点加
// .auth-layout-v2 作用域（只作用于 live 页，旧演示原型共用 styles/auth.css
// 但不带 v2 类名、版式原样不动）；品牌区底部能力行改为三行能力清单
// （数据集/模型/训练，各带一行说明），表单区改走灰底白卡、kicker 改
// 柔和底色小标签、品牌标识改圆形，见 styles/auth.css 的 Stage 58-6 一节。
export function renderAuth({ initialized = true, enabled = false, registration = false, reset = false, invitation = "", invitations_enabled = false, self_registration_enabled = false, platform_name = "模训平台" } = {}, error = "") {
  const setup = !initialized && enabled;
  const locked = !initialized && !enabled;
  const register = initialized && registration;
  const canRegister = invitations_enabled || self_registration_enabled;
  // 表单区引导文案（kicker + 标题 + 说明），按当前态取；注册已关闭时
  // 说明改走关闭口径，与表单位置的“注册已关闭”提示一致。
  const [kicker, title, desc] = setup ? ["首次设置", "设置管理员", "创建管理员账号与第一个工作空间。"]
    : register ? ["加入工作空间", self_registration_enabled ? "注册账号" : "邀请注册", canRegister ? "注册账号，开始使用工作空间。" : "注册已关闭，请联系管理员。"]
    : reset ? ["找回账号", "重置密码", "输入管理员签发的 8 位重置码，设置新密码。"]
    : locked ? ["欢迎回来", "登录工作空间", "平台尚未完成初始化，请联系管理员。"]
    : ["欢迎回来", "登录工作空间", "登录后继续管理你的数据集、模型与训练任务。"];
  return `<div class="auth-layout auth-layout-v2"><section class="auth-aside"><div class="auth-brand"><span class="auth-brand-mark">模</span><span>${e(platform_name)}</span></div><div class="auth-aside-content"><span class="auth-eyebrow">MODEL TRAINING PLATFORM</span><h1>模型研发<br/>工作空间</h1><div class="auth-rule"></div><p>在同一个工作空间里管理数据集、模型与训练任务。</p></div><ul class="auth-capabilities"><li><strong>数据集</strong><span>版本管理与样本浏览</span></li><li><strong>模型</strong><span>版本、评估与在线服务</span></li><li><strong>训练</strong><span>作业编排与节点调度</span></li></ul></section>
    <main class="auth-main"><div class="auth-mobile-brand"><span class="auth-brand-mark">模</span>${e(platform_name)}</div><div class="auth-box"><div class="auth-intro"><span class="auth-kicker">${e(kicker)}</span><h2>${e(title)}</h2><p>${e(desc)}</p></div>
    <div data-auth-error class="notice notice-danger" role="alert" ${error ? "" : "hidden"}>${e(error)}</div>
    ${locked || register && !canRegister ? `<div class="notice">${locked ? "请联系管理员完成初始化" : "注册已关闭"}</div>` : reset ? `<form class="auth-form" data-form="reset-password">
      ${input("账号", "account", "", 'required maxlength="64" autocomplete="username" pattern="[a-zA-Z0-9][a-zA-Z0-9_.-]{2,63}"')}
      ${input("重置码（8 位，管理员签发，15 分钟内有效）", "code", "", 'required minlength="8" maxlength="8" autocomplete="off"')}
      ${input("新密码（至少 12 位）", "password", "", 'type="password" required minlength="12" maxlength="256" autocomplete="new-password"')}
      ${input("确认新密码", "confirm", "", 'type="password" required minlength="12" maxlength="256" autocomplete="new-password"')}
      <button class="btn btn-primary auth-submit" type="submit">重置密码${icon("arrow", 16)}</button></form>` : `<form class="auth-form" data-form="${setup ? "setup" : register ? "register" : "login"}">
      ${register && (invitations_enabled || invitation) ? input(self_registration_enabled ? "邀请码（选填）" : "邀请码", "invitation", invitation, `${self_registration_enabled ? "" : "required "}minlength="20" maxlength="200" autocomplete="off"`) : ""}
      ${input("账号", "account", setup ? "admin" : "", 'required maxlength="64" autocomplete="username" pattern="[a-zA-Z0-9][a-zA-Z0-9_.-]{2,63}"')}
      ${setup || register ? input("姓名", "display_name", "", 'required maxlength="100" autocomplete="name"') : ""}${setup ? input("工作空间名称", "workspace_name", "研发工作空间", 'required maxlength="100"') : ""}
      <div class="field"><label for="live-password">${setup || register ? "密码（至少 12 位）" : "密码"}</label><div class="password-wrap"><input id="live-password" name="password" type="password" class="input" required maxlength="256" ${setup || register ? 'minlength="12"' : ""} autocomplete="${setup || register ? "new-password" : "current-password"}" /><button class="password-toggle" type="button" data-action="toggle-password" aria-label="显示密码">${icon("eye", 17)}</button></div></div>
      ${setup || register ? input("确认密码", "confirm", "", 'type="password" required minlength="12" maxlength="256" autocomplete="new-password"') : ""}
      <button class="btn btn-primary auth-submit" type="submit">${setup ? "创建并进入" : register ? "注册并进入" : "登录"}${icon("arrow", 16)}</button></form>`}${initialized ? `<div class="auth-switch"><a href="#/login">账号登录</a>${reset ? "" : `<a href="#/reset-password">忘记密码</a>`}${canRegister ? `<a href="#/register">${self_registration_enabled ? "注册账号" : "邀请注册"}</a>` : ""}</div>` : ""}</div></main></div>`;
}
