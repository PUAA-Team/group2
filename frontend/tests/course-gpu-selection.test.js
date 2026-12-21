import test from "node:test";
import assert from "node:assert/strict";
import { gpuOptions } from "../live/resource-options.js";
import { captureDraft, initialDraft, jobPayload } from "../live/training-wizard.js";

test("GPU dropdown uses stable identification and hides unauthorized, mock and non-training devices", () => {
  const device = { id:"card", name:"RTX", kind:"cuda", hardware_id:"nvidia:GPU-stable", selectable:true, memory_mb:4096 };
  const nodes = [{ id:"real", name:"真实", devices:[device, {...device,id:"no", hardware_id:"denied",selectable:false},
    {...device,id:"inference", purpose:"inference"}] }, {id:"mock", name:"模拟", inventory:{is_mock:true},devices:[device]}];
  const choices = gpuOptions(nodes,"","card",2048);
  assert.match(choices, /nvidia:GPU-stable/);
  assert.doesNotMatch(choices, /denied|模拟|inference/);
  assert.match(gpuOptions(nodes,"", "card",8192), /当前不可选/);
});

test("real draft copy preserves its pin but switching compute mode discards it", () => {
  const ctx={workspace:{id:"ws"},params:new URLSearchParams("copy=job"),data:{options:{models:[{id:"m",task_type:"text_classification"}]}}};
  const draft=initialDraft(ctx,{id:"job",name:"副本",model_version_id:"m",device_kind:"cuda",node_id:"n",device_id:"card",config:{}});
  assert.equal(jobPayload(draft.values).device_id,"card");
  const form=new FormData();
  form.set("mock_mode","mock");
  form.set("gpu_count","2");
  form.set("device_kind","cuda");
  captureDraft(draft,form);
  assert.equal(jobPayload(draft.values).device_id,undefined);
  assert.equal(jobPayload(draft.values).gpu_count,2);
  assert.equal(jobPayload(draft.values).node_id,null);
});
