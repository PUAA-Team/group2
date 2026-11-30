// Stage 34-4 旧版 frontend/js/ 控制台 renderAudit 死分支清理（32-3 残留）：
// 核查结论：不删。旧版控制台是自包含演示原型（frontend/index.html 加载
// ./js/app.js，全部状态为本地演示数据），其 renderAudit 渲染的是演示本地
// 的 state.audit，不是后端审计接口；全目录无任何后端请求（无 fetch、
// XMLHttpRequest、WebSocket、/api/v1），根本不存在“审计加载分支”；
// /admin/audit 路由、侧边栏“操作记录”入口与工作台“全部记录”链接均在，
// 是演示原型内可达的功能页，且 pages.test.js 已覆盖其渲染；32-3 轮已明
// 确把旧版同名函数排除在本轮范围外。本文件把上述核查结论钉成测试，
// 防止后轮按同一错误前提重复尝试删除。
import test from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { SEED_STATE } from "../js/data.js";
import { renderAudit } from "../js/pages/admin.js";
import { ADMIN_NAV } from "../js/ui.js";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

function jsFiles(dir) {
  const out = [];
  for (const entry of readdirSync(new URL(dir, import.meta.url), { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) out.push(...jsFiles(path));
    else if (entry.name.endsWith(".js")) out.push(path);
  }
  return out;
}

test("旧版控制台无任何后端请求：不存在可删的审计加载分支", () => {
  const files = jsFiles("../js/");
  assert.ok(files.length > 0, "应扫到旧版控制台脚本");
  for (const file of files) {
    const source = read(file);
    assert.doesNotMatch(source, /\bfetch\s*\(/, `${file} 不应调用 fetch`);
    assert.doesNotMatch(source, /XMLHttpRequest/, `${file} 不应使用 XMLHttpRequest`);
    assert.doesNotMatch(source, /WebSocket/, `${file} 不应使用 WebSocket`);
    assert.doesNotMatch(source, /\/api\/v1\//, `${file} 不应请求后端接口`);
  }
});

test("renderAudit 渲染演示本地审计记录，不依赖后端", () => {
  const html = renderAudit(structuredClone(SEED_STATE));
  assert.match(html, /操作记录/);
  assert.match(html, /提交训练/);
  assert.match(html, /安全帽检测 · 基线 02/);
  assert.match(html, /发布模型/);
  assert.match(html, /客服意图识别 v1/);
  assert.doesNotMatch(html, /undefined|NaN/);
});

test("renderAudit 空审计列表不崩溃", () => {
  const state = structuredClone(SEED_STATE);
  state.audit = [];
  const html = renderAudit(state);
  assert.match(html, /操作记录/);
  assert.match(html, /<tbody><\/tbody>/);
});

test("演示原型内 /admin/audit 路由、导航与工作台链接均在", () => {
  const app = read("../js/app.js");
  assert.match(app, /path === "\/admin\/audit".*renderAudit\(state\)/);
  assert.deepEqual(
    ADMIN_NAV.find((item) => item[1] === "/admin/audit"),
    ["操作记录", "/admin/audit", "audit"]);
  const home = read("../js/pages/home.js");
  assert.match(home, /#\/admin\/audit/);
});
