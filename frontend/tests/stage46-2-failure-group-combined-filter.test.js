// Stage 46-2 分组条组合筛选链接双向保留：真实分组链接在当前已选 mock=true
// 时保留该参数，mock 组链接在当前已选 failure_type 时保留该类型；高亮按
// 两参数同步算（真实分组要求类型与 mock 同时匹配，mock 组要求 mock=true
// 且类型与当前一致或未选类型）。
import test from "node:test";
import assert from "node:assert/strict";
import { failureSummaryStrip } from "../live/workflows.js";

const summary = { total_failed: 4, groups: [
  { error_type: "out_of_memory", error_label: "显存不足", count: 1,
    first_seen_at: "2026-11-12T10:00:00Z", last_seen_at: "2026-11-12T10:00:00Z",
    latest_job_id: "j3", latest_job_name: "真实显存爆了", latest_error: "CUDA out of memory" },
  { error_type: "timeout", error_label: "执行超时", count: 1,
    first_seen_at: "2026-11-13T10:00:00Z", last_seen_at: "2026-11-13T10:00:00Z",
    latest_job_id: "j4", latest_job_name: "真实超时", latest_error: "执行超时" },
],
mock_group: { error_type: "mock", error_label: "演示数据", count: 2,
  first_seen_at: "2026-11-10T10:00:00Z", last_seen_at: "2026-11-11T10:00:00Z",
  latest_job_id: "j2", latest_job_name: "演示超时", latest_error: "执行超时" } };

function strip(params = new URLSearchParams()) {
  const html = failureSummaryStrip({ path: "/runs", params, data: { failureSummary: summary } });
  assert.equal(typeof html, "string", "分组条未返回字符串");
  assert.ok(!html.includes("undefined"), "分组条泄露了 undefined");
  return html;
}

// 取含指定分组标签的锚点整段，便于同时断言链接与高亮。
function anchorFor(html, label) {
  const match = html.match(new RegExp(`<a href="[^"]*"[^>]*><span>${label}</span>.*?</a>`));
  assert.ok(match, `未找到 ${label} 分组的链接`);
  return match[0];
}

test("mock=true 已选时真实分组链接保留 mock 参数、且真实分组不高亮", () => {
  const html = strip(new URLSearchParams("status=failed&mock=true"));
  // 真实分组链接保留 mock=true，点击进组合筛选（mock 演示失败 + 该错误类型）
  assert.ok(html.includes('href="#/runs?status=failed&failure_type=out_of_memory&mock=true"'), "显存分组链接应保留 mock=true");
  assert.ok(html.includes('href="#/runs?status=failed&failure_type=timeout&mock=true"'), "超时分组链接应保留 mock=true");
  // mock=true 时只有 mock 组高亮，真实分组即使类型未选也不高亮
  assert.ok(!anchorFor(html, "显存不足").includes('class="is-active"'), "mock=true 时真实分组不应高亮");
  assert.ok(!anchorFor(html, "执行超时").includes('class="is-active"'), "mock=true 时真实分组不应高亮");
  assert.ok(anchorFor(html, "演示数据").includes('class="is-active"'), "mock 组仍应高亮");
});

test("failure_type 已选时 mock 组链接保留该类型，组合态下两组均不高亮", () => {
  const typed = strip(new URLSearchParams("status=failed&failure_type=out_of_memory"));
  assert.ok(typed.includes('href="#/runs?status=failed&failure_type=out_of_memory&mock=true"'), "mock 组链接应保留已选的 failure_type");
  // 已选中的真实分组链接是切回用的仅失败筛选，且带高亮；mock 组不亮
  const oomAnchor = anchorFor(typed, "显存不足");
  assert.ok(oomAnchor.includes('href="#/runs?status=failed"'), "已选中的真实分组链接应回到仅失败状态筛选");
  assert.ok(oomAnchor.includes('class="is-active"'), "仅选类型时真实显存分组应高亮");
  assert.ok(!anchorFor(typed, "演示数据").includes('class="is-active"'), "仅选类型时 mock 组不应高亮");
  // 组合态：类型与 mock 同时选上，列表是 mock 演示失败中该类型子集，
  // 两组计数口径都与当前列表不完全一致，故两组均不高亮；两处链接都指向组合态本身
  const combined = strip(new URLSearchParams("status=failed&failure_type=out_of_memory&mock=true"));
  assert.ok(!combined.includes('class="is-active"'), "组合态下不应有任何分组高亮");
  assert.ok(combined.includes('href="#/runs?status=failed&failure_type=out_of_memory&mock=true"'), "组合态下真实分组链接仍指向组合筛选");
});
