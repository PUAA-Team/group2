import test from "node:test";
import assert from "node:assert/strict";
import { diagnoseLogs, filterLogs, highlight, logRows } from "../live/training-logs.js";
import { loadWorkflow } from "../live/workflows.js";

const events = [
  { seq: 1, type: "started", payload: {} },
  { seq: 2, type: "log", created_at: "2026-10-01T09:20:31Z", payload: { message: "初始化" } },
  { seq: 3, type: "metric", payload: { loss: 0.23 } },
  { seq: 4, type: "log", payload: { message: "CUDA out of memory", level: "ERROR" } },
];

test("日志沿用执行序号，兼容旧消息并按级别、序号和文本搜索", () => {
  const rows = logRows(events);
  assert.deepEqual(rows.map(row => row.seq), [2, 4]);
  assert.equal(rows[0].level, "INFO");
  assert.match(rows[0].time, /^\d\d:\d\d:31$/);
  assert.equal(filterLogs(rows, "", "#4")[0].seq, 4);
  assert.equal(filterLogs(rows, "ERROR", "cuda")[0].seq, 4);
  assert.deepEqual(filterLogs(rows, "WARN", ""), []);
  assert.deepEqual(highlight("a.[a.[", ".["), ["a", ".[", "a", ".[", ""]);
});

test("本地诊断区分排队、设备内存、损失异常和空数据", () => {
  const diag = diagnoseLogs(logRows(events), { device_kind: "cuda", config: { batch_size: 32 } });
  assert.match(diag.title, /显存/);
  assert.match(diag.steps[0], /16/);
  assert.deepEqual(diag.evidence, [4]);
  assert.match(diagnoseLogs([], { status: "queued", queue_reason: "等待兼容的 Worker 运行环境" }).steps[0], /依赖/);
  assert.match(diagnoseLogs([{ seq: 13, text: "loss=NaN" }], {}).title, /非有限/);
  assert.match(diagnoseLogs([{ seq: 14, text: "训练失败：数据集为空", level: "ERROR" }], { status: "failed" }).steps[0], /样本/);
  assert.equal(diagnoseLogs([], { status: "succeeded" }).title, "暂无日志");
});

test("连续三次训练损失下降、验证损失上升才提示可能过拟合", () => {
  const data = [1, 2, 3, 4].map(i => ({ seq: i * 2, text: `loss=${1/i}  val_loss=${i}` }));
  assert.match(diagnoseLogs(data, {}).detail, /可能出现过拟合/);
  assert.deepEqual(diagnoseLogs(data, {}).evidence, [2, 4, 6, 8]);
  assert.equal(diagnoseLogs(data.slice(1), {}).tone, "normal");
  assert.equal(diagnoseLogs(data.map(row => ({ ...row, text: "loss=0.2" })), {}).tone, "normal");
});

test("轮询只补取新增事件，执行切换不复用原选择的日志", async () => {
  const ctx = { workspace: { id: "w" }, path: "/runs/j", params: new URLSearchParams("tab=logs"),
    data: {}, access: { actions: [] } };
  const item = { id: "j", kind: "train", workspace_id: "w", execution: { id: "e", event_seq: 2 } };
  const cursors = [];
  const api = { async request(url) {
    if (!url.includes("/events?")) return { data: structuredClone(item) };
    const after = Number(url.split("after=")[1]);
    cursors.push(after);
    return { data: events.slice(after, item.execution.event_seq) };
  } };
  ctx.data = await loadWorkflow(api, ctx);
  item.execution.event_seq = 4;
  ctx.data = await loadWorkflow(api, ctx);
  assert.deepEqual(ctx.data.events, events);
  ctx.data = await loadWorkflow(api, ctx);
  item.execution.id = "other";
  ctx.data = await loadWorkflow(api, ctx);
  assert.deepEqual(cursors, [0, 2, 0]);
  assert.deepEqual(ctx.data.events, events);
});
