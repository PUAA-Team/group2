import test from "node:test";
import assert from "node:assert/strict";
import { computeDialog, renderCompute, saveCompute } from "../live/compute.js";
import { captureDraft, initialDraft, jobPayload, renderWizard } from "../live/training-wizard.js";
import { nodeOptions } from "../live/resource-options.js";

const ws = { id: "w1", name: "演示空间" };
const ctx = { path: "/admin/resources", params: new URLSearchParams("tab=connect"),
  workspace: ws, workspaces: [ws], data: {}, session: { user: { is_admin: true }, access: { actions: ["resources.manage"] } } };

test("资源管理可创建独立 Mock 节点，但无管理权限时没有创建按钮", async () => {
  assert.match(renderCompute(ctx), /创建模拟节点/);
  assert.doesNotMatch(renderCompute({ ...ctx, session: { ...ctx.session, access: { actions: [] } } }), /创建模拟节点/);
  assert.match(computeDialog({kind: "mock-node-new"}, ctx).fields, /name="gpu_count"[^>]*max="8"/);
  const form = new FormData();
  Object.entries({workspace_id: "w1", name: " Mock ", gpu_count: "3", memory_mb: "4096"}).forEach(([k,v]) => form.set(k,v));
  const result = await saveCompute({request: async (path, opts) => {
    assert.equal(path, "/admin/mock-nodes");
    assert.deepEqual(opts.body, {workspace_id:"w1", name:"Mock", gpu_count:3, memory_mb:4096});
    return {data:{id:"node1"}};
  }}, {kind:"mock-node-new"}, form, ctx);
  assert.match(result.destination, /node=node1/);
});

test("训练表单切换模式改变节点和卡数，且草稿往返保留模拟选项", () => {
  const training = {workspace:ws, data:{nodes:[]}, params:new URLSearchParams(), access:{actions:["training.write"]}};
  const draft = initialDraft(training);
  assert.equal(jobPayload(draft.values).mock, false);
  assert.equal(jobPayload(draft.values).gpu_count, 1);
  draft.values.node_id = "real_node";
  const form = new FormData();
  form.set("mock_mode", "mock");
  captureDraft(draft, form);
  assert.equal(draft.values.node_id, "");
  assert.equal(draft.values.device_kind, "cuda");
  form.set("gpu_count", "4");
  captureDraft(draft, form);
  assert.equal(jobPayload(draft.values).mock, true);
  assert.equal(jobPayload(draft.values).gpu_count, 4);
  draft.step = 2;
  training.wizard = draft;
  assert.match(renderWizard(training), /模拟 GPU 卡数/);
  assert.match(renderWizard(training), /真实训练/);
  const edit = initialDraft({...training, params:new URLSearchParams("edit=mock")}, {...jobPayload(draft.values), id:"mock"});
  assert.equal(edit.values.mock, true);
  assert.equal(edit.values.gpu_count, 4);
  form.set("mock_mode", "real");
  captureDraft(draft, form);
  assert.equal(jobPayload(draft.values).mock, false);
  assert.equal(jobPayload(draft.values).gpu_count, 1);
});

test("资源下拉不混入其他任务类型的节点，且模拟模式按同一节点卡数过滤", () => {
  const node = (id, is_mock, count) => ({id,name:id,inventory:{is_mock},approved:true,
      devices:Array.from({length:count},()=>({kind:"cuda",present:true}))});
  const nodes = [node("REAL",false,4),node("SMALL",true,1),node("BIG",true,4)];
  assert.match(nodeOptions(nodes,"train","cuda"), /REAL/);
  assert.doesNotMatch(nodeOptions(nodes,"train","cuda"), /SMALL|BIG/);
  const mock = nodeOptions(nodes,"train","cuda","",true,true,3);
  assert.match(mock, /BIG/);
  assert.doesNotMatch(mock, /REAL|SMALL/);
});
