// Stage 47-2 失败分组条组合态一键回到仅失败筛选：46-2 残留——组合态下
// 两处分组链接都指向组合态本身、无一键回到仅失败状态筛选的入口；本阶段
// 在“失败原因”标题行追加“仅失败任务”链接（只带 ?status=failed），
// 任一筛选已选时出现，未选任何筛选时不出现。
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

const resetLink = '<a class="entity-link" href="#/runs?status=failed">仅失败任务</a>';

function strip(params = new URLSearchParams()) {
  const html = failureSummaryStrip({ path: "/runs", params, data: { failureSummary: summary } });
  assert.equal(typeof html, "string", "分组条未返回字符串");
  assert.ok(!html.includes("undefined"), "分组条泄露了 undefined");
  return html;
}

test("组合态与单筛选态均出现“仅失败任务”链接且指向仅失败筛选", () => {
  const combined = strip(new URLSearchParams("status=failed&failure_type=out_of_memory&mock=true"));
  assert.ok(combined.includes(resetLink), "组合态应出现回到仅失败筛选的链接");
  const typed = strip(new URLSearchParams("status=failed&failure_type=timeout"));
  assert.ok(typed.includes(resetLink), "仅选类型时也应出现该链接");
  const mocked = strip(new URLSearchParams("status=failed&mock=true"));
  assert.ok(mocked.includes(resetLink), "仅选 mock 时也应出现该链接");
  // 链接在标题行（分组汇总区之前），不是分组链接、不带高亮
  //（56-3：分组汇总区改走横向平铺卡片 .ds-failure-groups，类名追加在
  // .console-summary 之后，链接仍应在标题行、汇总区之前）。
  assert.ok(combined.indexOf(resetLink) < combined.indexOf('<section class="console-summary ds-failure-groups"'), "该链接应在标题行、分组汇总区之前");
  assert.ok(!combined.split('<section class="console-summary ds-failure-groups"')[0].includes('class="is-active"'), "标题行链接不应带分组高亮");
});

test("未选任何筛选时不出现“仅失败任务”链接", () => {
  const html = strip(new URLSearchParams("status=failed"));
  assert.ok(!html.includes("仅失败任务"), "未筛选时不应出现该链接");
  assert.ok(!html.includes("entity-link"), "未筛选时标题行不应多出链接");
});
