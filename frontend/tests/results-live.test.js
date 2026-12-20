import test from "node:test";
import assert from "node:assert/strict";
import { loadResults, renderResults, renderCallHistory, selectEvaluation, selectedEvaluations } from "../live/results.js";
import { clearInactiveServiceData, refreshPendingCall, renderWorkflow, saveWorkflow, workflowAction, workflowDialog, workflowNavPath } from "../live/workflows.js";

const context = path => ({ path, page: 1, params: new URLSearchParams(), workspace: { id: "w1" },
  access: { actions: ["training.read", "services.write"] }, data: {} });

test("评估对比保留全部所选ID，缺失指标不补零", async () => {
  const ctx = context("/evaluation/compare"); ctx.params.append("ids", "one"); ctx.params.append("ids", "two");
  let endpoint;
  await loadResults({ async request(path) { endpoint = path; return { data: {} }; } }, ctx);
  const query = new URLSearchParams(endpoint.split("?")[1]); assert.deepEqual(query.getAll("ids"), ["one", "two"]);
  ctx.data = { dataset: { id: "d1", name: "固定数据", number: 1 }, task_type: "text_classification", config: {},
    items: [{ id: "one", name: "<img>", metrics: { accuracy: 0 }, model_name: "分类" }, { id: "two", metrics: { loss: 0.5 }, model_name: "分类" }] };
  const html = renderResults(ctx); assert.ok(html.includes("0.00%") && html.includes("—"));
  assert.ok(html.includes("&lt;img&gt;") && !html.includes("<img>"));
});

test("评估对比保留零错分，隐藏训练参数和无权访问的错误样本", () => {
  const ctx = context("/evaluation/compare");
  ctx.data = { dataset: { name: "测试集" }, task_type: "text_classification", config: { epochs: 5, max_length: 256 },
    items: [{ id: "a", metrics: { error_sample_count: 0 } }, { id: "b", errors_available: true, metrics: { error_sample_count: 1 } }] };
  const html = renderResults(ctx);
  assert.match(html, /错分样本<\/td><td>0<\/td><td>1<span class="metric-delta delta-worse"/);
  assert.doesNotMatch(html, /训练轮次|最大序列长度|错误样本/);
  ctx.access.actions.push("datasets.read");
  assert.match(renderResults(ctx), /evaluation\/errors\/b/);
  ctx.data.task_type = "llm_sft";
  assert.match(renderResults(ctx), /最大序列长度/);
  assert.doesNotMatch(renderResults(ctx), /错分样本/);
});

test("只有已完成评估可选择，对比操作使用独立页面", () => {
  const ctx = context("/evaluation"); ctx.data = { data: [{ id: "one", name: "运行中", kind: "evaluate", status: "running", result: {} }] };
  const html = renderWorkflow(ctx); assert.match(html, /name="ids"[^>]*disabled/);
  assert.ok(html.includes('data-form="evaluation-compare"'));
});

test("调用历史不渲染请求正文，未知耗时显示缺失", () => {
  const ctx = context("/runs/s1"); ctx.data.callHistory = { data: [{ id: "c1", status: "failed", input: { text: "private-input" }, result: { text: "private-output" } }] };
  const html = renderCallHistory(ctx);
  assert.ok(!html.includes("private-") && html.includes("—"));
});

test("运行中的评估不提供错误样本入口", () => {
  const ctx = context('/runs/e1');
  ctx.data.item = { id: 'e1', name: '评估', kind: 'evaluate', status: 'running', config: {}, snapshot: {}, result: {} };
  assert.ok(!renderWorkflow(ctx).includes('/evaluation/errors/'));
});

test("密钥轮换经过确认弹窗，新值仅留内存", async () => {
  const ctx = context("/api-keys");
  const modal = { kind: "key-rotate", workspaceId: "w1", item: { id: "k1", name: "内部服务" } };
  assert.equal(workflowDialog(modal, ctx).submit, "确认轮换");
  let endpoint;
  await saveWorkflow({ async request(path) { endpoint = path; return { data: { key: "one-time-value" } }; } }, modal, new FormData(), ctx);
  assert.ok(endpoint.endsWith("/k1/rotate")); assert.equal(ctx.generatedKey, "one-time-value");
});

test("缺少指定产物时不能自动改选其他权重", () => {
  const ctx = context("/runs/t1");
  ctx.data.options = { models: [{ id: "other", status: "available", version: "v2" }], datasets: [] };
  for (const kind of ["evaluate", "service"]) {
    const dialog = workflowDialog({ kind: "job-new", item: { kind, model_version_id: "missing" } }, ctx);
    assert.ok(dialog.readOnly);
    assert.match(dialog.fields, /版本不可用/);
    assert.doesNotMatch(dialog.fields, /value="other"/);
  }
});

test("服务列表展示空闲策略和版本，部署正确传递超时", async () => {
  const ctx = context("/services");
  ctx.data.data = [{ id: "s", name: "分类服务", model_version: "run-42", status: "ready", config: { idle_timeout_minutes: 15 } }];
  const html = renderWorkflow(ctx);
  assert.match(html, /run-42/);
  assert.match(html, /15 分钟/);
  assert.doesNotMatch(html, /准确率|Macro F1/);
  const form = new FormData();
  form.set("idle_timeout_minutes", "15");
  form.set("model_version_id", "v");
  let payload;
  const api = { async request(path, { body }) { payload = body; return { data: { id: "s" } }; } };
  await saveWorkflow(api, { kind: "job-new", workspaceId: "w1", item: { kind: "service" } }, form, ctx);
  assert.equal(payload.config.idle_timeout_minutes, 15);
});

test("指令微调评估仅展示任务适用的指标和操作", () => {
  const ctx = context("/runs/e");
  ctx.access.actions.push("datasets.read");
  ctx.data.item = { id: "e", name: "评估", kind: "evaluate", model_version_id: "v", status: "succeeded",
    snapshot: { task_type: "llm_sft" }, config: {}, result: { loss: 0, perplexity: 1, response_tokens: 12 } };
  const html = renderWorkflow(ctx);
  assert.match(html, /困惑度/);
  assert.match(html, /响应 Token/);
  assert.match(html, /workflow-deploy/);
  assert.doesNotMatch(html, /准确率|Macro F1|错误样本/);
});

test("服务和评估详情高亮所属菜单，离开密钥页后清除一次性值", () => {
  const ctx = context("/api-keys");
  ctx.generatedKeyWorkspace = ctx.workspace.id;
  ctx.generatedKey = "local-test";
  clearInactiveServiceData(ctx);
  assert.equal(ctx.generatedKey, "local-test");
  ctx.path = "/runs/s1";
  ctx.data.item = { kind: "service" };
  clearInactiveServiceData(ctx);
  assert.equal(ctx.generatedKey, null);
  assert.equal(workflowNavPath(ctx), "/services");
  ctx.data.item.kind = "evaluate";
  assert.equal(workflowNavPath(ctx), "/evaluation");
  ctx.path = "/api-keys";
  ctx.generatedKey = "local-test";
  ctx.generatedKeyWorkspace = "another";
  clearInactiveServiceData(ctx);
  assert.equal(ctx.generatedKey, null);
});

test("评估创建时不默认使用训练集，提交失败后重试复用原草稿", async () => {
  const ctx = context("/evaluation");
  const model = { id: "m1", status: "available", name: "分类", version: "v1", task_type: "text_classification" };
  ctx.data.options = { models: [model], datasets: [{ id: "d1", task_type: model.task_type, name: "样例", number: 1, provenance: { partition: "test" } }] };
  const modal = { kind: "job-new", item: { kind: "evaluate", model_version_id: "m1" }, workspaceId: "w1" };
  const dialog = workflowDialog(modal, ctx);
  assert.match(dialog.fields, /请选择评估数据版本/);
  assert.match(dialog.fields, /样例 .*测试集/);
  const form = new FormData();
  form.set("submit_now", "on");
  form.set("dataset_version_id", "d1");
  form.set("model_version_id", "m1");
  const methods = [];
  const api = { async request(path, { method }) {
    methods.push(method);
    if (methods.length === 2) throw new Error("服务暂时不可用");
    return { data: { id: "j", kind: "evaluate", revision: 1 } };
  } };
  await assert.rejects(saveWorkflow(api, modal, form, ctx));
  assert.equal((await saveWorkflow(api, modal, form, ctx)).destination, "/runs/j");
  assert.deepEqual(methods, ["POST", "POST", "PATCH", "POST"]);
});

test("服务历史只为本人已结束的调用展示查看结果，详情不回显原输入", async () => {
  const ctx = context("/runs/s1");
  ctx.access.actions.push("services.invoke");
  ctx.data.item = { id: "s1", kind: "service", status: "stopped" };
  ctx.data.callHistory = { data: [
    { id: "self", is_mine: true, status: "succeeded" },
    { id: "busy", is_mine: true, status: "pending" },
    { id: "other", is_mine: false, status: "succeeded" }
  ] };
  const html = renderCallHistory(ctx);
  assert.equal(html.match(/workflow-call-result/g)?.length, 1);
  const api = { async request(path) {
    assert.equal(path, "/workspaces/w1/calls/self");
    return { data: { id: "self", job_id: "s1", status: "succeeded", elapsed_ms: 0,
      input: { text: "private-input" }, result: { label: "<tag>", scores: { "<tag>": 0.75 } } } };
  } };
  let dialog;
  await workflowAction("workflow-call-result", "self", { ctx, api, openModal(kind, item) {
    assert.ok(!item.input);
    dialog = workflowDialog({ kind, item }, ctx);
  } });
  assert.ok(dialog.readOnly);
  assert.match(dialog.fields, /&lt;tag&gt;/);
  assert.match(dialog.fields, /75.00%/);
  assert.match(dialog.fields, /0 ms/);
  assert.doesNotMatch(dialog.fields, /private-input|<tag>/);
  ctx.access.actions = [];
  assert.doesNotMatch(renderCallHistory(ctx), /workflow-call-result/);
});

test("显示控制端预计停止时间，有请求排队时不显示过期时间", () => {
  const ctx = context("/runs/s1");
  ctx.data.item = { id: "s1", kind: "service", name: "测试", status: "ready", config: { idle_timeout_minutes: 10 } };
  ctx.data.callStatistics = { pending: 0, idle_stop_at: "2026-12-17T18:23:54+08:00" };
  assert.match(renderWorkflow(ctx), /预计空闲停止/);
  ctx.data.callStatistics.pending = 1;
  assert.doesNotMatch(renderWorkflow(ctx), /预计空闲停止/);
  assert.match(renderWorkflow(ctx), /请求完成后重新计时/);
  ctx.data.item.status = "stopped";
  assert.doesNotMatch(renderWorkflow(ctx), /预计空闲停止|重新计时/);
});

test("切换空间后移除已完成的推理结果，撤销后不再展示密钥", async () => {
  const ctx = context("/api-keys");
  ctx.callResult = { job_id: "s1", result: { text: "old" } };
  ctx.generatedKey = "test";
  ctx.generatedKeyWorkspace = "w1";
  clearInactiveServiceData(ctx);
  assert.equal(ctx.callResult, null);
  await saveWorkflow({ request: async () => ({}) }, { kind: "key-revoke", workspaceId: "w1", item: { id: "key" } }, new FormData(), ctx);
  assert.equal(ctx.generatedKey, null);
});

test("过期轮询不覆盖新请求，丢失或无权读取的调用解除等待", async () => {
  const ctx = context("/runs/s1");
  ctx.pendingCall = { id: "c1", jobId: "s1", workspaceId: "w1" };
  const api = { async request() {
    ctx.pendingCall = { ...ctx.pendingCall, id: "c2" };
    return { data: { id: "c1", status: "succeeded", result: { text: "stale" } } };
  } };
  await refreshPendingCall(api, ctx);
  assert.equal(ctx.pendingCall.id, "c2");
  assert.equal(ctx.callResult, undefined);
  await refreshPendingCall({ async request() { throw { status: 404 }; } }, ctx);
  assert.equal(ctx.pendingCall, null);
  assert.equal(ctx.callResult.status, "failed");
  assert.match(ctx.callResult.result.error, /无法读取/);
});

test("跨页勾选在刷新后保留，禁止不同评估集混选，切换空间清空", () => {
  const ctx = context("/evaluation");
  const job = { id: "a", dataset_version_id: "d1", task_type: "text_classification", name: "评估", status: "succeeded" };
  ctx.data.data = [job];
  assert.equal(selectEvaluation(ctx, "a", true), "");
  assert.match(renderWorkflow(ctx), /name="ids"[^>]*checked/);
  ctx.page = 2;
  ctx.data.data = [{ ...job, id: "b" }, { ...job, id: "c", dataset_version_id: "d2" }];
  assert.match(selectEvaluation(ctx, "c", true), /相同数据版本/);
  assert.equal(selectEvaluation(ctx, "b", true), "");
  assert.deepEqual(selectedEvaluations(ctx).map(item => item.id), ["a", "b"]);
  assert.match(renderWorkflow(ctx), /已选 2/);
  for (const id of ["d", "e", "f", "g", "h"]) ctx.data.data.push({ ...job, id });
  for (const id of ["d", "e", "f", "g"]) assert.equal(selectEvaluation(ctx, id, true), "");
  assert.match(selectEvaluation(ctx, "h", true), /最多选择/);
  ctx.workspace.id = "w2";
  clearInactiveServiceData(ctx);
  assert.deepEqual(selectedEvaluations(ctx), []);
});
