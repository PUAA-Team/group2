import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { renderAuth } from "../live/pages/auth.js";
import { icon } from "../live/components.js";
import { togglePasswordVisibility } from "../live/events.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

function passwordControl(html, id) {
  const start = html.indexOf(`id="${id}"`);
  assert.notEqual(start, -1, `缺少密码输入框 ${id}`);
  const end = html.indexOf("</button>", start);
  assert.notEqual(end, -1, `密码输入框 ${id} 缺少可见性按钮`);
  return html.slice(start, end + "</button>".length);
}

test("首次设置的两个密码框使用同一种可见性控件，并分别绑定输入框", () => {
  const html = renderAuth({ initialized: false, enabled: true });
  assert.equal((html.match(/class="password-wrap"/g) || []).length, 2);

  for (const id of ["live-password", "live-confirm"]) {
    const control = passwordControl(html, id);
    assert.match(control, /type="password"/);
    assert.match(control, /class="password-toggle"/);
    assert.match(control, /data-action="toggle-password"/);
    assert.ok(control.includes(`data-password-target="${id}"`));
    assert.match(control, /aria-label="显示密码"/);
    assert.match(control, /aria-pressed="false"/);
    assert.ok(control.includes(icon("eye", 17)));
  }
});

test("认证表单隐藏 Edge 原生密码查看和清除按钮", () => {
  const css = readFileSync(join(root, "styles", "auth.css"), "utf8");
  assert.match(css, /::-ms-reveal\s*\{\s*display:\s*none;?\s*\}/);
  assert.match(css, /::-ms-clear\s*\{\s*display:\s*none;?\s*\}/);
});

test("密码可见时切换为闭眼，隐藏时恢复睁眼，且两个密码框互不影响", () => {
  const fields = {
    "live-password": { type: "password" },
    "live-confirm": { type: "password" },
  };
  const attributes = {};
  const button = {
    dataset: { passwordTarget: "live-password" },
    innerHTML: icon("eye", 17),
    setAttribute(name, value) { attributes[name] = value; },
  };
  const previousDocument = globalThis.document;
  globalThis.document = { getElementById: id => fields[id] };
  try {
    togglePasswordVisibility(button);
    assert.equal(fields["live-password"].type, "text");
    assert.equal(fields["live-confirm"].type, "password");
    assert.equal(attributes["aria-label"], "隐藏密码");
    assert.equal(attributes["aria-pressed"], "true");
    assert.equal(button.innerHTML, icon("eyeClosed", 17));

    togglePasswordVisibility(button);
    assert.equal(fields["live-password"].type, "password");
    assert.equal(attributes["aria-label"], "显示密码");
    assert.equal(attributes["aria-pressed"], "false");
    assert.equal(button.innerHTML, icon("eye", 17));
  } finally {
    globalThis.document = previousDocument;
  }
});

test("登录布局保留流程图、密码重置和按策略显示的注册入口", () => {
  const closed = renderAuth({ platform_name: "<测试平台>" });
  assert.match(closed, /准备数据.*运行训练.*评估模型.*发布服务/s);
  assert.match(closed, /&lt;测试平台&gt;/);
  assert.match(closed, /data-form="login"/);
  assert.match(closed, /href="#\/reset-password"/);
  assert.doesNotMatch(closed, /href="#\/register"/);
  assert.match(closed, /pattern="\[a-zA-Z0-9\]\[a-zA-Z0-9_\.\\-/);
  const invite = renderAuth({ registration: true, invitations_enabled: true, invitation: "test-invite" });
  assert.match(invite, /href="#\/register" aria-current="page"/);
  assert.match(invite, /data-form="register"/);
  assert.match(invite, /name="invitation" value="test-invite" required/);
  const open = renderAuth({ registration: true, self_registration_enabled: true });
  assert.match(open, /<h1>注册账号<\/h1>/);
  assert.match(open, /autocomplete="new-password"/);
  assert.match(renderAuth({ reset: true }), /data-form="reset-password"/);
});
