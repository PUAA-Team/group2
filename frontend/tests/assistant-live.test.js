import test from "node:test";
import assert from "node:assert/strict";
import { assistantDialog, renderAssistant, saveAssistant } from "../live/assistant.js";
import { renderAnnotation } from "../live/annotation-view.js";
import { saveAnnotation } from "../live/data-actions.js";

const context = () => ({ path: "/assistants/r1", page: 1, params: new URLSearchParams(), workspace: { id: "w1" },
  session: { user: { id: "u1" } }, access: { actions: ["assistants.use", "datasets.write", "training.write"] },
  data: { id: "r1", purpose: "annotation", status: "preview", created_by: "u1", source: {},
    preview: { text: '<script>alert(1)</script>', images: [{ index: 0, data_url: "data:image/png;base64,AA==" }] } } });

test("智能辅助展示实际外发图像、转义文本；仅创建人可确认及采纳", () => {
  const ctx = context();
  let html = renderAssistant(ctx);
  assert.ok(html.includes('src="data:image/png;base64,AA=="'));
  assert.ok(html.includes("&lt;script&gt;") && !html.includes("<script>"));
  assert.ok(html.includes('data-action="assistant-confirm"'));
  ctx.data.status = "succeeded"; ctx.data.created_by = "other";
  html = renderAssistant(ctx);
  assert.ok(!html.includes('data-action="assistant-apply"'));
});

test("配置连接严格使用空间白名单，图像单次最多四张", () => {
  const ctx = context();
  ctx.assistantOptions = { policy: { enabled: true, connection_ids: ["allowed"], scopes: ["image_samples"], max_samples: 20 },
    connections: [{ id: "allowed", name: "已授权", capabilities: ["vision"] }, { id: "other", name: "未授权", capabilities: ["vision"] }] };
  ctx.data = { dataset: { task_type: "image_classification" }, samples: Array.from({ length: 10 }, (_, index) => ({ index })) };
  const dialog = assistantDialog({ kind: "assistant-annotation-new" }, ctx);
  assert.ok(!dialog.fields.includes('value="other"'));
  assert.equal((dialog.fields.match(/name="sample_indices"/g) || []).length, 4);
});

test("空间授权可指定默认文本模型并单独开放个人模型", async () => {
  const ctx = context();
  ctx.assistantOptions = { policy: { revision: 3, enabled: true, connection_ids: ["text"],
    scopes: ["agent"], agent_default_id: "text", allow_personal_agent: true },
    connections: [{ id: "text", name: "文本", model: "t", capabilities: ["text"] },
      { id: "image", name: "图像", model: "v", capabilities: ["vision"] }] };
  const modal = { kind: "assistant-policy", workspaceId: "w1" };
  const html = assistantDialog(modal, ctx).fields;
  const select = html.match(/<select[^>]*name="agent_default_id"[^>]*>(.*?)<\/select>/)[1];
  assert.match(select, /value="text"[^>]*selected/);
  assert.doesNotMatch(select, /value="image"/);
  assert.match(html, /name="allow_personal_agent" checked/);
  const form = new FormData();
  for (const [field, value] of Object.entries({ agent_default_id: "text", allow_personal_agent: "on",
    enabled: "on", connection_ids: "text", scopes: "agent" })) form.set(field, value);
  let payload;
  await saveAssistant({ request(_url, opts) { payload = opts.body; } }, modal, form, ctx);
  assert.equal(payload.agent_default_id, "text");
  assert.equal(payload.allow_personal_agent, true);
  assert.deepEqual(payload.scopes, ["agent"]);
});

test("取消所有候选勾选时阻断采纳请求", async () => {
  const ctx = context(); let called = false;
  await assert.rejects(() => saveAssistant({ request() { called = true; } },
    { kind: "assistant-apply", workspaceId: "w1", item: ctx.data }, new FormData(), ctx), /请选择/);
  assert.equal(called, false);
});

test("指令标注保留输入修订并使用真实字段提交", async () => {
  const ctx = context(); ctx.path = "/annotation/b1";
  ctx.data = { id: "b1", name: "指令", status: "open", dataset: { name: "数据", task_type: "llm_sft" },
    source_version: { number: 1 }, counts: { total: 1 }, can_edit: true, labels: [],
    samples: [{ index: 0, source: { instruction: "原指令", input: "原输入", output: "输出" }, result: { edits: { input: "已修改" } } }] };
  assert.ok(renderAnnotation(ctx).includes('name="instruction"'));
  assert.ok(renderAnnotation(ctx).includes("已修改"));
  // FormData由浏览器提供，测试中只替换构造以核对载荷，不启动浏览器。
  const Original = globalThis.FormData;
  globalThis.FormData = class { get() { return "新输出"; } };
  try {
    let body;
    await saveAnnotation({ async request(path, options) { body = options.body; } }, ctx,
      { dataset: { sampleIndex: "0", revision: "1" }, elements: { namedItem(key) { return { value: key === "input" ? "" : "新指令" }; } } }, false);
    assert.deepEqual(body.edits, { instruction: "新指令", input: "" });
    assert.equal(body.value, "新输出");
  } finally { globalThis.FormData = Original; }
});

test("输出 Token 配置遵循服务端范围，不改变每日次数与默认值", async () => {
  const ctx = context();
  ctx.assistantOptions = { policy: { revision: 2, scopes: [] }, connections: [] };
  const modal = { kind: "assistant-policy", workspaceId: "w1" };
  assert.match(assistantDialog(modal, ctx).fields, /name="max_tokens" value="1024"[^>]*max="4096"/);
  ctx.assistantOptions.policy_limits = { max_tokens: 8192 };
  const html = assistantDialog(modal, ctx).fields;
  assert.match(html, /name="max_tokens" value="1024"[^>]*max="8192"/);
  assert.match(html, /name="daily_requests" value="30"[^>]*max="1000"/);
  assert.match(html, /每次模型输出上限（Token）/);
  assert.match(html, /实际输出仍受所选模型限制/);
  const form = new FormData();
  for (const [name, value] of Object.entries({ max_tokens: "8192", daily_requests: "30", max_samples: "5", max_characters: "12000" })) {
    form.set(name, value);
  }
  await saveAssistant({ request(url, opts) {
    assert.equal(url, "/workspaces/w1/assistant-policy");
    assert.equal(opts.body.max_tokens, 8192);
    assert.equal(opts.body.daily_requests, 30);
  } }, modal, form, ctx);
});
