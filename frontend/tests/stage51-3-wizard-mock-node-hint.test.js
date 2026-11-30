// Stage 51-3 作业创建向导指定 mock 节点时提示结果为演示数据（50-1 延伸）：
// 创建作业时显式指定 mock 节点且设备种类为 cuda 时，创建表单在提交前即
// 提示“该作业将跑在演示节点上，结果为演示数据”；只提示、不拦截、不改创建
// 口径。核查结论：后端 job-options 不返回节点，节点来自 GET {base}/resources
//（ctx.data.nodes，含节点名与设备型号），前端已有判定口径可复用——与后端
// node_is_mock / job_is_mock 同一口径（节点名 mock- 开头，或任一设备型号
// mock 前缀）；提示放在向导第 2 步计算资源区与第 3 步核对页，以及新建/编辑
// 作业弹窗，改选节点/设备时由 change 联动实时刷新显隐。
import test from "node:test";
import assert from "node:assert/strict";
import { renderWizard, ensureDraft } from "../live/training-wizard.js";
import { workflowDialog } from "../live/workflows.js";
import { isMockNodeId, mockNodeHintText, syncMockNodeHint } from "../live/resource-options.js";

const HINT = "该作业将跑在演示节点上，结果为演示数据。";

const nodes = [
  { id: "mock-1", name: "mock-演示节点", devices: [{ kind: "cpu", name: "CPU" }, { kind: "cuda", name: "mock GeForce RTX 4090" }] },
  { id: "real-1", name: "真实节点", devices: [{ kind: "cpu", name: "CPU" }, { kind: "cuda", name: "RTX test" }] },
  { id: "mock-name-only", name: "mock-未开开关", devices: [{ kind: "cpu", name: "CPU" }, { kind: "cuda", name: "RTX test" }] },
];

function context() {
  return { workspace: { id: "w1" }, params: new URLSearchParams(""), access: { actions: ["training.write", "datasets.write"] }, data: {
    options: { models: [{ id: "m1", name: "文本模型", version: "v1", task_type: "text_classification", trainer_id: "text-classifier-v1" }],
      datasets: [{ id: "d1", dataset_id: "data1", name: "文本数据", task_type: "text_classification", number: 1, sample_count: 20 }] },
    projects: [], nodes } };
}

const makeForm = (deviceKind, nodeId) => {
  const hint = { hidden: true, textContent: "" };
  const form = {
    querySelector: selector => selector === "[data-mock-node-hint]" ? hint : null,
    elements: { namedItem: name => name === "device_kind" ? { value: deviceKind } : name === "node_id" ? { value: nodeId } : null },
  };
  return { form, hint };
};

test("指定 mock 节点 + cuda 时向导与弹窗提示出现，改选后联动刷新显隐", () => {
  // 判定口径：设备型号 mock 前缀与节点名 mock- 前缀都算演示节点。
  assert.equal(isMockNodeId(nodes, "mock-1"), true);
  assert.equal(isMockNodeId(nodes, "mock-name-only"), true, "节点名 mock- 开头同样算演示节点");
  assert.equal(isMockNodeId(nodes, "real-1"), false);
  assert.equal(mockNodeHintText(nodes, "mock-1", "cuda"), HINT);
  assert.equal(mockNodeHintText(nodes, "mock-name-only", "cuda"), HINT);
  // 向导第 2 步与第 3 步核对页都提示。
  const ctx = context(), draft = ensureDraft(ctx);
  draft.values.device_kind = "cuda"; draft.values.node_id = "mock-1"; draft.values.dataset_version_id = "d1";
  draft.step = 2;
  const step2 = renderWizard(ctx);
  assert.ok(step2.includes(HINT), "第 2 步计算资源区应提示");
  assert.ok(!step2.includes(`data-mock-node-hint hidden`), "第 2 步提示不应隐藏");
  draft.step = 3;
  assert.ok(renderWizard(ctx).includes(HINT), "第 3 步核对页提交前应提示");
  // 新建作业弹窗同样提示。
  const dialog = workflowDialog({ kind: "job-new", item: { kind: "train", node_id: "mock-1", device_kind: "cuda" } }, ctx);
  assert.ok(dialog.fields.includes(HINT), "新建作业弹窗应提示");
  // change 联动实时刷新：改选真实节点 / 改设备为 CPU 后提示隐藏，改回后重现。
  const { form, hint } = makeForm("cuda", "mock-1");
  syncMockNodeHint(form, nodes);
  assert.equal(hint.hidden, false, "mock 节点 + cuda 应显示提示");
  assert.equal(hint.textContent, HINT);
  const { form: form2, hint: hint2 } = makeForm("cuda", "real-1");
  syncMockNodeHint(form2, nodes);
  assert.equal(hint2.hidden, true, "改选真实节点后提示应隐藏");
  const { form: form3, hint: hint3 } = makeForm("cpu", "mock-1");
  syncMockNodeHint(form3, nodes);
  assert.equal(hint3.hidden, true, "设备改回 CPU 后提示应隐藏");
});

test("指定真实节点或 CPU 作业时不提示，自动选择节点时也不提示", () => {
  assert.equal(mockNodeHintText(nodes, "real-1", "cuda"), "");
  assert.equal(mockNodeHintText(nodes, "mock-1", "cpu"), "");
  assert.equal(mockNodeHintText(nodes, "", "cuda"), "", "自动选择节点时不提示");
  assert.equal(mockNodeHintText(nodes, "gone", "cuda"), "", "未知节点不提示");
  const ctx = context(), draft = ensureDraft(ctx);
  draft.values.device_kind = "cuda"; draft.values.node_id = "real-1"; draft.step = 2;
  const step2 = renderWizard(ctx);
  assert.ok(!step2.includes(HINT), "真实节点不应提示");
  assert.ok(step2.includes(`data-mock-node-hint hidden`), "真实节点时提示元素应隐藏");
  draft.values.device_kind = "cpu"; draft.values.node_id = "mock-1";
  assert.ok(!renderWizard(ctx).includes(HINT), "CPU 作业不应提示");
  const dialog = workflowDialog({ kind: "job-new", item: { kind: "train", node_id: "real-1", device_kind: "cuda" } }, ctx);
  assert.ok(!dialog.fields.includes(HINT), "新建作业弹窗真实节点不应提示");
  // 无提示元素的表单联动不做任何事、不抛错。
  syncMockNodeHint({ querySelector: () => null, elements: { namedItem: () => null } }, nodes);
});
