// Stage 45-3 失败聚合 mock 单独分组：分组条展示 mock 组及数量，点击进
// mock=true 的失败筛选；已选中的 mock 组再点一次回到仅失败状态筛选；
// 无 mock 失败作业时不渲染 mock 组；后端分组口径见后端测试。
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

function strip(params = new URLSearchParams(), data = { failureSummary: summary }) {
  const html = failureSummaryStrip({ path: "/runs", params, data });
  assert.equal(typeof html, "string", "分组条未返回字符串");
  assert.ok(!html.includes("undefined"), "分组条泄露了 undefined");
  return html;
}

test("分组条展示 mock 组及数量，点击进 mock=true 的失败筛选", () => {
  const html = strip();
  assert.ok(html.includes("演示数据"), "应展示 mock 组标签");
  assert.ok(html.includes("<strong>2 次</strong>"), "mock 组应展示自己的数量");
  assert.ok(html.includes('href="#/runs?status=failed&mock=true"'), "mock 组应链接到 mock=true 的失败筛选");
  assert.ok(html.includes("4 个失败任务"), "总数应计全部失败作业");
  // 真实分组仍在，mock 组排在真实分组之后
  assert.ok(html.indexOf("显存不足") < html.indexOf("演示数据"), "mock 组应在真实分组之后展示");
  assert.ok(html.indexOf("执行超时") < html.indexOf("演示数据"), "mock 组应在真实分组之后展示");
});

test("mock=true 时 mock 组高亮，再点一次回到仅失败状态筛选", () => {
  const html = strip(new URLSearchParams("status=failed&mock=true"));
  assert.ok(html.includes('class="is-active" aria-current="true"'), "mock 筛选下 mock 组应高亮");
  assert.ok(html.includes('href="#/runs?status=failed"'), "已选中的 mock 组链接应回到仅失败状态筛选");
  // 真实分组未被高亮
  assert.ok(!html.includes('failure_type=out_of_memory" class="is-active"'), "真实分组不应同时高亮");
});

test("无 mock 失败作业时不渲染 mock 组", () => {
  const html = strip(new URLSearchParams(), { failureSummary: { ...summary, total_failed: 2, mock_group: null } });
  assert.ok(!html.includes("演示数据"), "无 mock 组时不应出现演示数据分组");
  assert.ok(!html.includes("mock=true"), "无 mock 组时不应出现 mock 筛选链接");
  assert.ok(html.includes("显存不足"), "真实分组仍正常展示");
});
