import test from "node:test";
import assert from "node:assert/strict";
import { renderWizard } from "../live/training-wizard.js";
import { renderDialog } from "../live/dialogs.js";

test("wizard exposes only the allowed types and does not silently edit a forbidden source", () => {
  const models=[{id:"text",name:"文字分类器",version:"v1", task_type:"text_classification"},{id:"image",name:"视觉模型",version:"v1",task_type:"image_classification"}];
  const ctx={workspace:{id:"ws"}, params:new URLSearchParams(),
    access:{actions:["training.write"]}, data:{options:{allowed_training_types:["text_classification"],models,datasets:[]}}};
  const html=renderWizard(ctx);
  assert.match(html, /文字分类器/);
  assert.doesNotMatch(html, /value="image_classification"|视觉模型/);
  ctx.params=new URLSearchParams("copy=j"); ctx.data.sourceJob={id:"j",name:"原作业",model_version_id:"image",config:{}};
  assert.match(renderWizard(ctx), /不允许启动来源配置的训练类型/);
});

test("admin user editor displays type controls and least-privilege semantics", () => {
  const html=renderDialog({kind:"user-edit",item:{id:"u",allow_actions:["training.type.llm_sft.write"]}}, {groups:[]});
  assert.match(html, /training.type.llm_sft.write" checked/);
  assert.match(html, /白名单取交集/);
});
