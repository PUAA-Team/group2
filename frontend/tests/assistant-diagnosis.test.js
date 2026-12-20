import test from "node:test";
import assert from "node:assert/strict";
import { renderTrainingDetail } from "../live/job-detail.js";
import { ensureDraft, persistTraining } from "../live/training-wizard.js";
import { assistantDialog, renderAssistant } from "../live/assistant.js";

function context() {
  const item = { id: "j1", name: "分类", kind: "train", status: "failed", device_kind: "cuda",
    model_version_id: "m1", dataset_version_id: "d1", config: { batch_size: 9, epochs: 3 },
    result: { failure_stage: "training", failure_code: "OUT_OF_MEMORY" } };
  return { workspace: { id: "w" }, params: new URLSearchParams("tab=logs"),
    access: { actions: ["assistants.use", "training.read", "training.write"] },
    data: { item, sourceJob: item, events: [{ type: "log", seq: 3, payload: { message: "OUT_OF_MEMORY <script>" } }],
      options: { models: [{ id: "m1", task_type: "text_classification" }], datasets: [{ id: "d1", task_type: "text_classification" }] } } };
}

test("失败训练从结构化证据生成副本，保存只写草稿，普通复制保留原值", async () => {
  const ctx = context(), html = renderTrainingDetail(ctx);
  assert.match(html, /本地诊断/);
  assert.match(html, /9 → 4/);
  assert.match(html, /#3 OUT_OF_MEMORY &lt;script&gt;/);
  ctx.params = new URLSearchParams("copy=j1&repair=oom&batch_size=63");
  const draft = ensureDraft(ctx);
  assert.equal(draft.values.batch_size, 4);
  assert.equal(draft.values.epochs, 3);
  assert.equal(ctx.data.item.config.batch_size, 9);
  const calls = [];
  await persistTraining({ async request(path, options) {
    calls.push(path);
    assert.equal(options.body.config.batch_size, 4);
    return { data: { id: "j2", status: "draft" } };
  } }, ctx, false);
  assert.deepEqual(calls, ["/workspaces/w/jobs"]);
  ctx.params = new URLSearchParams("copy=j1");
  assert.equal(ensureDraft(ctx).values.batch_size, 9);
});

test("Vue 训练日志接管日志列表时仍显示诊断与配置副本", () => {
  const ctx = context();
  const html = renderTrainingDetail({ ...ctx, trainingLogs: true });
  assert.match(html, /本地诊断/);
  assert.match(html, /repair=oom/);
  assert.doesNotMatch(html, /data-form="logs-search"/);
});

test("诊断区分失败阶段，不从日志指令、错误阶段或最低批量生成修改", () => {
  for (const [stage, text] of [["input_transfer", "输入传输"], ["artifact_upload", "产物上传"],
    ["model_loading", "模型加载"], ["preparing", "环境准备"], ["unknown", "证据不足"]]) {
    const ctx = context();
    ctx.data.item.result = { failure_stage: stage, failure_code: "RUNTIME_ERROR" };
    assert.ok(renderTrainingDetail(ctx).includes(text));
    assert.doesNotMatch(renderTrainingDetail(ctx), /repair=oom/);
    ctx.params = new URLSearchParams("copy=j1&repair=oom");
    assert.equal(ensureDraft(ctx).values.batch_size, 9);
  }
  const ctx = context();
  ctx.data.item.config.batch_size = 1;
  assert.match(renderTrainingDetail(ctx), /已为 1/);
  assert.doesNotMatch(renderTrainingDetail(ctx), /repair=oom/);
  ctx.data.item.status = "succeeded";
  assert.doesNotMatch(renderTrainingDetail(ctx), /本地诊断/);
});

test("只读、权限撤回、编辑及版本不可选时不能套用修复", () => {
  const ctx = context();
  ctx.access.actions = ["training.read", "assistants.use"];
  assert.doesNotMatch(renderTrainingDetail(ctx), /repair=oom/);
  ctx.params = new URLSearchParams("copy=j1&repair=oom");
  assert.equal(ensureDraft(ctx).values.batch_size, 9);
  for (const change of [
    c => { c.access.actions = ["training.read", "training.write"]; },
    c => { c.params.set("edit", "j1"); },
    c => { c.data.options.models = [{ id: "m2" }]; },
    c => { c.data.options.datasets = []; },
  ]) {
    const c = context();
    c.params = new URLSearchParams("copy=j1&repair=oom");
    change(c);
    assert.equal(ensureDraft(c).values.batch_size, 9);
  }
});

function result(purpose, data, source = {}) {
  return { ...context(), path: "/assistants/r1", session: { user: { id: "u" } },
    data: { id: "r1", purpose, status: "succeeded", created_by: "u", source, result: data } };
}

test("缺少训练配置外发授权时，在日志预览前提示缺失项", () => {
  const ctx = context();
  ctx.assistantOptions = { policy: { enabled: true, scopes: ["logs"], connection_ids: ["m"] },
    connections: [{ id: "m", name: "模拟模型", capabilities: ["text"] }] };
  const modal = { kind: "assistant-logs-new" };
  const blocked = assistantDialog(modal, ctx);
  assert.equal(blocked.readOnly, true);
  assert.match(blocked.fields, /训练配置/);
  ctx.assistantOptions.policy.scopes.push("configuration");
  assert.match(assistantDialog(modal, ctx).fields, /name="log_start"/);
});

test("标注按界面序号标出未返回的样本", () => {
  const ctx = result("annotation", { samples: [{ index: 0, value: "好" }] }, { sample_indices: [0, 2] });
  assert.match(renderAssistant(ctx), /未返回建议的样本：3/);
});

test("参数对照区分未变化项，弹窗只提供实际变化的参数", () => {
  const ctx = result("parameters", { suggestions: [{ field: "epochs", value: 2, reason: "保持" },
    { field: "batch_size", value: 4, reason: "降低占用" }] }, { job: { config: { epochs: 2, batch_size: 8 } } });
  assert.match(renderAssistant(ctx), /原值/);
  const dialog = assistantDialog({ kind: "assistant-apply", item: ctx.data }, ctx);
  assert.match(dialog.fields, /8 → 4/);
  assert.doesNotMatch(dialog.fields, /value="epochs"/);
  ctx.data.result.suggestions.pop();
  assert.doesNotMatch(renderAssistant(ctx), /data-action="assistant-apply"/);
});

test("日志解释引用脱敏片段、转义内容、无调整不采纳，兼容旧预览", () => {
  const ctx = result("logs", { causes: [{ reason: "原因", evidence: [3], steps: ["检查"] }], suggestions: [] });
  ctx.data.preview = { text: JSON.stringify({ logs: [{ seq: 3, text: "<script>已脱敏" }] }) };
  const html = renderAssistant(ctx);
  assert.match(html, /#3 · &lt;script&gt;已脱敏/);
  assert.doesNotMatch(html, /<script>|data-action="assistant-apply"/);
  ctx.data.preview.text = "旧格式";
  assert.match(renderAssistant(ctx), /#3/);
});

test("复制或编辑模拟任务保留卡数，模拟故障不生成真实显存修复建议", async () => {
  const ctx = context();
  Object.assign(ctx.data.item, { mock: true, gpu_count: 4, node_id: "mock-node" });
  assert.match(renderTrainingDetail(ctx), /并未执行真实训练|未执行真实训练/);
  assert.doesNotMatch(renderTrainingDetail(ctx), /repair=oom/);
  for (const route of ["copy=j1", "edit=j1"]) {
    ctx.params = new URLSearchParams(route);
    const draft = ensureDraft(ctx);
    assert.equal(draft.values.mock, true);
    assert.equal(draft.values.gpu_count, 4);
    assert.equal(draft.values.batch_size, 9);
  }
  ctx.params = new URLSearchParams("copy=j1");
  ensureDraft(ctx);
  const calls = [];
  await persistTraining({ async request(path, options) {
    calls.push(path);
    assert.equal(options.body.mock, true);
    assert.equal(options.body.gpu_count, 4);
    return { data: { id: "new-mock", status: "draft" } };
  } }, ctx, false);
  assert.deepEqual(calls, ["/workspaces/w/jobs"]);
});
