// Stage 25-1 失败原因按错误类型筛选：分组条点击进该错误类型的筛选（不只是
// 失败状态），已选中的分组再点一次取消该类型筛选并高亮；筛选条件贯通列表请求
// 与空态文案；失败聚合接口支持按错误类型过滤（后端测试覆盖）。
import test from "node:test";
import assert from "node:assert/strict";
import { renderWorkflow, failureSummaryStrip } from "../live/workflows.js";

const workspace = { id: "wsp_1", name: "研发组" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "", groups: [],
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true } },
  access: { actions: ["models.write", "datasets.write", "training.read", "training.write", "services.write", "assistants.use"], quota: {}, role: "admin" },
  templates: [] };
const pagination = { total: 2, page: 1, page_size: 20 };
const summary = { total_failed: 3, groups: [
  { error_type: "out_of_memory", error_label: "显存不足", count: 2,
    first_seen_at: "2026-11-10T10:00:00Z", last_seen_at: "2026-11-11T10:00:00Z",
    latest_job_id: "j2", latest_job_name: "显存爆了2", latest_error: "CUDA out of memory" },
  { error_type: "empty_error", error_label: "未记录原因", count: 1,
    first_seen_at: "2026-11-13T10:00:00Z", last_seen_at: "2026-11-13T10:00:00Z",
    latest_job_id: "j3", latest_job_name: "没写原因", latest_error: null },
] };

function jobsCtx(overrides = {}) {
  return { ...base, path: "/runs", ...overrides,
    data: { data: [
      { id: "j1", name: "失败任务", task_type: "text_classification", status: "failed", device_kind: "cuda",
        result: {}, model_name: "模型A", dataset_name: "数据A", dataset_number: 2, created_at: "2026-11-27T00:00:00Z" },
    ], pagination, projects: [], failureSummary: summary, ...(overrides.data || {}) } };
}

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("<script>alert"), `${label} 输出未转义的 script`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("分组条链接带 failure_type，点击进该错误类型的筛选", () => {
  const html = check(renderWorkflow(jobsCtx()), "按类型筛选链接");
  assert.ok(html.includes('href="#/runs?status=failed&failure_type=out_of_memory"'), "显存不足组应链接到按类型筛选");
  assert.ok(html.includes('href="#/runs?status=failed&failure_type=empty_error"'), "未记录原因组应链接到按类型筛选");
  assert.ok(!html.includes('aria-current="true"'), "未筛选时不应有选中分组");
});

test("已选中的分组高亮，再点一次取消该类型筛选", () => {
  const params = new URLSearchParams("status=failed&failure_type=out_of_memory");
  const html = check(renderWorkflow(jobsCtx({ params })), "已选中分组");
  assert.ok(html.includes('class="is-active" aria-current="true"'), "选中分组应高亮并标注当前状态");
  assert.ok(html.includes('href="#/runs?status=failed"'), "选中分组的链接应回到仅失败状态筛选");
  // 另一分组仍可点进自己的类型筛选
  assert.ok(html.includes('href="#/runs?status=failed&failure_type=empty_error"'), "未选中分组仍链接到自己的类型筛选");
});

test("failure_type 筛选下列表为空时显示无符合条件的空态", () => {
  const params = new URLSearchParams("status=failed&failure_type=timeout");
  const html = check(renderWorkflow(jobsCtx({ params, data: { data: [], failureSummary: summary } })), "类型筛选空态");
  assert.ok(html.includes("没有符合筛选条件的任务"), "带类型筛选的空列表应提示无符合条件");
  assert.ok(html.includes("失败原因"), "空列表时分组条仍展示，可切换其他类型");
});

test("分组条在无选中类型时不标注 aria-current", () => {
  const strip = failureSummaryStrip({ params: new URLSearchParams(), data: { failureSummary: summary } });
  assert.ok(!strip.includes("is-active"), "无选中类型时分组条不应高亮");
  const active = failureSummaryStrip({ params: new URLSearchParams("failure_type=empty_error"), data: { failureSummary: summary } });
  assert.ok(active.includes('class="is-active" aria-current="true"'), "选中未记录原因组应高亮");
  assert.ok(active.includes("failure_type=out_of_memory"), "另一分组链接仍带自己的类型");
});
