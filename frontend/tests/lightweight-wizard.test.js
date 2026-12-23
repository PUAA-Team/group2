import test from "node:test";
import assert from "node:assert/strict";
import { initialDraft, renderWizard, updateTask } from "../live/training-wizard.js";
import { workflowDialog } from "../live/workflows.js";

const qwen = { id: "q", task_type: "llm_sft", trainer_id: "qwen-lora-v1", name: "Qwen", version: "base-v1", source_ref: "Qwen/Qwen3-0.6B" };
const small = { id: "s", task_type: "llm_sft", trainer_id: "smollm2-lora-v1", name: "SmolLM2‑135M LoRA", version: "base-v1", source_ref: "HuggingFaceTB/SmolLM2-135M-Instruct" };
const adapter = { ...small, id: "a", source_ref: "artifact://job-a", version: "run-a", status: "available", adapter_rank: 8 };
const dead = { ...small, id: "dead", name: "外部不可训练模型", trainable: false };
const actions = ["training.write", "models.write", "datasets.write"];
const fixture = (models, allowed = ["llm_sft"], auth = actions) => ({
  workspace: { id: "ws" }, params: new URLSearchParams(), access: { actions: auth },
  data: { options: { models, allowed_training_types: allowed, datasets: [] }, projects: [], nodes: [], parameterTemplates: [] },
});

test("同一任务按模型切换从 Qwen CUDA 到 Smol CPU，不带走节点或显卡", () => {
  const ctx = fixture([qwen, small, dead]);
  const draft = ctx.wizard = initialDraft(ctx);
  assert.equal(draft.values.device_kind, "cuda");
  draft.values.node_id = "cuda-node";
  draft.values.device_id = "gpu0";
  updateTask(draft, ctx.data.options, "llm_sft", small.id, qwen.id);
  assert.equal(draft.values.device_kind, "cpu");
  assert.equal(draft.values.node_id, "");
  assert.equal(draft.values.device_id, "");
  const model = renderWizard(ctx);
  assert.match(model, /SmolLM2/);
  assert.match(model, /从预训练底模做 LoRA/);
  assert.doesNotMatch(model, /外部不可训练模型/);
  draft.step = 2;
  assert.match(renderWizard(ctx), /value="cpu" selected/);
  updateTask(draft, ctx.data.options, "llm_sft", qwen.id, small.id);
  assert.equal(draft.values.device_kind, "cuda");
  assert.doesNotMatch(renderWizard(ctx), /<option value="cpu"/);
});

test("轻量模板入口与既有权限一致，上传或训练出的 Adapter 写明二次微调", () => {
  assert.match(renderWizard(fixture([qwen])), /添加本类型轻量模型和样本/);
  assert.doesNotMatch(renderWizard(fixture([qwen], ["llm_sft"], ["training.write"])), /添加本类型轻量模型和样本/);
  assert.doesNotMatch(renderWizard(fixture([qwen, small], ["text_classification"])), /SmolLM2/);
  const x = fixture([adapter]);
  assert.match(renderWizard(x), /从已有 Adapter 二次微调/);
  x.wizard.step = 2;
  assert.equal(x.wizard.values.lora_rank, 8);
  assert.match(renderWizard(x), /8（继承 Adapter）/);
  assert.doesNotMatch(renderWizard(x), /<option value="16">16<\/option>/);
  const modal = workflowDialog({ kind: "job-new", item: { kind: "service", model_version_id: "a" } }, x);
  assert.match(modal.fields, /name="inference_mode"/);
  assert.match(modal.fields, /value="cpu" selected/);
});
