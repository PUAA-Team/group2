import test from "node:test";
import assert from "node:assert/strict";
import { AUTO_REFRESH_INTERVAL_MS, autoRefreshControl, hasRunningTask } from "../live/auto-refresh.js";
import { loadPreferences, savePreferences } from "../live/preferences.js";
import { renderTrainingDetail } from "../live/job-detail.js";
import { renderWorkflow } from "../live/workflows.js";
import { renderDataWorkflow } from "../live/data-workflows.js";
import { renderAnnotation } from "../live/annotation-view.js";

const metricChart = () => "";
function context(path, data, ui = {}) {
  return { path, page: 1, q: "", params: new URLSearchParams(), workspace: { id: "w1" },
    access: { actions: ["datasets.read", "datasets.write", "training.write", "training.read", "assistants.use", "services.write"] },
    session: { user: { id: "u1", display_name: "成员" } }, ui: { autoRefresh: true, ...ui }, data };
}
const job = (status, kind = "train") => ({ id: "j1", name: "任务甲", status, kind, config: { epochs: 5 }, snapshot: {}, created_at: "2026-11-27T00:00:00Z", result: {} });

test("自动刷新只在运行中任务上开启，轮询间隔 3 秒", () => {
  assert.equal(AUTO_REFRESH_INTERVAL_MS, 3000);
  for (const status of ["queued", "preparing", "running", "ready", "stopping"])
    assert.ok(hasRunningTask(context("/runs/j1", { item: job(status), events: [] })), status);
  for (const status of ["draft", "succeeded", "failed", "stopped", "cancelled"])
    assert.ok(!hasRunningTask(context("/runs/j1", { item: job(status), events: [] })), status);
  assert.ok(!hasRunningTask(context("/runs", { data: [] })));
  assert.ok(hasRunningTask(context("/runs", { data: [job("succeeded"), job("running")] })));
  assert.ok(!hasRunningTask(context("/runs", { data: [job("succeeded"), job("failed")] })));
});

test("数据处理与标注批次按各自的进行中状态判定", () => {
  const operation = status => context("/data-operations/o1", { item: { id: "o1", name: "处理", status, kind: "clean", progress: {}, candidates: [] } });
  assert.ok(hasRunningTask(operation("queued")) && hasRunningTask(operation("running")));
  assert.ok(!hasRunningTask(operation("review")) && !hasRunningTask(operation("published")) && !hasRunningTask(operation("failed")));
  const batch = status => context("/annotation/a1", { id: "a1", status, counts: {}, dataset: {}, source_version: {}, samples: [], pagination: {} });
  assert.ok(hasRunningTask(batch("open")));
  assert.ok(!hasRunningTask(batch("submitted")) && !hasRunningTask(batch("approved")));
  assert.ok(hasRunningTask(context("/data-operations", { data: [{ status: "queued" }] })));
  assert.ok(!hasRunningTask(context("/data-operations", { data: [{ status: "published" }] })));
});

test("计算节点有已预留执行才轮询，智能辅助按排队/进行中与待回包判定", () => {
  assert.ok(hasRunningTask(context("/monitor", { data: [{ id: "n1", devices: [{ reserved_execution_id: "j1" }] }] })));
  assert.ok(!hasRunningTask(context("/monitor", { data: [{ id: "n1", devices: [{}] }] })));
  assert.ok(hasRunningTask(context("/assistants", { data: [{ status: "running" }] })));
  assert.ok(!hasRunningTask(context("/assistants", { data: [{ status: "succeeded" }] })));
  assert.ok(hasRunningTask(context("/runs/j1", { item: job("succeeded"), events: [] }) ) === false);
  const ctx = context("/runs/j1", { item: job("succeeded"), events: [] });
  ctx.pendingCall = { id: "c1", workspaceId: "w1" };
  assert.ok(hasRunningTask(ctx));
});

test("开关默认开启、持久化往返，关闭后控件不勾选", () => {
  const storage = new Map();
  const fake = { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) };
  assert.equal(loadPreferences(fake).autoRefresh, true);
  savePreferences(fake, { navOpen: {}, sidebarCollapsed: false, sidebarScroll: 0, workspaceId: "", autoRefresh: false });
  assert.equal(loadPreferences(fake).autoRefresh, false);
  assert.equal(JSON.parse(fake.getItem("model-platform-live-preferences")).autoRefresh, false);
  const on = autoRefreshControl(context("/runs/j1", { item: job("running"), events: [] }));
  assert.ok(on.includes('data-auto-refresh checked') && on.includes("自动刷新"));
  const off = autoRefreshControl(context("/runs/j1", { item: job("running"), events: [] }, { autoRefresh: false }));
  assert.ok(off.includes("data-auto-refresh") && !off.includes("checked"));
  assert.equal(autoRefreshControl(context("/runs/j1", { item: job("succeeded"), events: [] })), "");
});

test("训练详情与服务详情运行中显示开关，已结束不显示", () => {
  const train = context("/runs/j1", { item: job("running"), events: [], options: { models: [], datasets: [] } });
  assert.ok(renderTrainingDetail(train, metricChart).includes("data-auto-refresh"));
  const done = context("/runs/j1", { item: job("succeeded"), events: [], options: { models: [], datasets: [] } });
  assert.ok(!renderTrainingDetail(done, metricChart).includes("data-auto-refresh"));
  const service = context("/runs/j1", { item: job("ready", "service"), events: [], callHistory: { data: [] }, callStatistics: {} });
  assert.ok(renderWorkflow(service).includes("data-auto-refresh"));
  const serviceDone = context("/runs/j1", { item: job("failed", "service"), events: [], callHistory: { data: [] }, callStatistics: {} });
  assert.ok(!renderWorkflow(serviceDone).includes("data-auto-refresh"));
});

test("数据处理详情与标注详情运行中显示开关，已结束不显示", () => {
  const running = context("/data-operations/o1", { item: { id: "o1", name: "处理", status: "running", kind: "clean", dataset_name: "集", version_number: 1, progress: { done: 1, total: 4 }, options: { seed: 42 }, candidates: [], created_at: "2026-11-27T00:00:00Z" }, preview: null, candidate: 0 });
  assert.ok(renderDataWorkflow(running).includes("data-auto-refresh"));
  const published = context("/data-operations/o1", { item: { id: "o1", name: "处理", status: "published", kind: "clean", dataset_name: "集", version_number: 1, progress: { done: 4, total: 4 }, options: { seed: 42 }, candidates: [], output_version_ids: [], created_at: "2026-11-27T00:00:00Z" }, preview: null, candidate: 0 });
  assert.ok(!renderDataWorkflow(published).includes("data-auto-refresh"));
  const annotation = context("/annotation/a1");
  annotation.data = { id: "a1", name: "标注任务", version_id: "v1", status: "open", counts: { approved: 0, total: 1 }, can_edit: true, can_review: true,
    dataset: { id: "d1", name: "样本", task_type: "text_classification" }, source_version: { number: 1 }, labels: ["正"], samples: [{ index: 0, source: { text: "甲", label: "" } }], pagination: { page: 1, page_size: 20, total: 1 } };
  assert.ok(renderAnnotation(annotation).includes("data-auto-refresh"));
  annotation.data.status = "approved";
  assert.ok(!renderAnnotation(annotation).includes("data-auto-refresh"));
});
