// Stage 47-5 failure_summary 区分真实失败数（45-3 残留）：响应新增
// real_failed 字段（真实失败作业数），标题行计数改为“X 个失败任务
// （其中真实 Y 个）”；无 mock 失败作业时 real_failed 等于总数，不重复
// 展示；旧响应缺 real_failed 字段时回落只显示总数。
import test from "node:test";
import assert from "node:assert/strict";
import { failureSummaryStrip } from "../live/workflows.js";

const summary = { total_failed: 4, real_failed: 2, groups: [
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

function strip(data) {
  const html = failureSummaryStrip({ path: "/runs", params: new URLSearchParams(), data: { failureSummary: data } });
  assert.equal(typeof html, "string", "分组条未返回字符串");
  assert.ok(!html.includes("undefined"), "分组条泄露了 undefined");
  return html;
}

test("标题行计数：有 mock 失败时显示总数与其中真实数，无 mock 失败时只显示总数", () => {
  const html = strip(summary);
  assert.ok(html.includes("4 个失败任务（其中真实 2 个）"), "有 mock 失败时标题行应区分真实失败数");
  const noMock = { ...summary, total_failed: 2, real_failed: 2, mock_group: null,
    groups: summary.groups };
  assert.ok(strip(noMock).includes("2 个失败任务</span>"), "无 mock 失败时标题行只显示总数");
  assert.ok(!strip(noMock).includes("其中真实"), "无 mock 失败时不应重复展示真实数");
});

test("旧响应缺 real_failed 字段时回落只显示总数", () => {
  const legacy = { total_failed: 4, groups: summary.groups, mock_group: summary.mock_group };
  const html = strip(legacy);
  assert.ok(html.includes("4 个失败任务</span>"), "旧响应标题行应只显示总数");
  assert.ok(!html.includes("其中真实"), "旧响应缺字段时不应出现真实数");
});
