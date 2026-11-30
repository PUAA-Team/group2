import test from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";

// Stage 40-5：旧版 frontend/js/ 演示原型整体下线评估（34-4 残留）。
// 结论：保留（见 docs/stage40-5/实施与验收.md）。本文件钉住该结论
// 所依赖的前提事实，任一前提被改动都会让测试先失败、提醒重评。

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

function walk(dir, out = []) {
  for (const name of readdirSync(new URL(dir, import.meta.url))) {
    const path = `${dir}/${name}`;
    if (statSync(new URL(path, import.meta.url)).isDirectory()) walk(path, out);
    else if (/\.(js|ts|vue)$/.test(name)) out.push(path);
  }
  return out;
}

test("生产前端 live/ 与 web/src 对演示原型目录零引用", () => {
  const offenders = [];
  for (const file of [...walk("../live"), ...walk("../web/src")]) {
    const text = read(file);
    if (/(?:\.\.\/js\/|["']\/js\/)/.test(text)) offenders.push(file);
  }
  assert.deepEqual(offenders, []);
});

test("演示原型入口仍接线到 ./js/app.js（本地 8765 演示可跑）", () => {
  const html = read("../index.html");
  assert.match(html, /模训平台 · 前端演示/);
  assert.match(html, /\.\/js\/app\.js\?v=console-4/);
  assert.match(html, /\.\/styles\/base\.css\?v=console-4/);
});

test("设计审查样例仍以 8765 原型为“原版”对照链接", () => {
  // 原型是 design-review 里“查看现有原型 / 现有原型 / 原版”链接的目标；
  // 下线原型会同时断掉这组对照链接（见 40-5 评估文档）。
  for (const file of ["../design-review/app.js", "../design-review/cloud-v2/shell.js", "../design-review/ui.js"]) {
    assert.match(read(file), /127\.0\.0\.1:8765\/#\/home/);
  }
});
