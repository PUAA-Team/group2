import { options } from "./components.js?v=stage57-10";
import { isMockNode } from "./compute.js?v=stage57-10";

// 演示（mock）节点判定（stage 51-3，52-1 起复用 compute.js 的 isMockNode）：
// 与后端 node_is_mock / job_is_mock 同一口径——节点名以 mock- 开头，或任一
// 设备型号以 mock 开头；判定逻辑只留一份，改口径时只改 compute.js。
export function isMockNodeId(nodes, nodeId) {
  const node = (nodes || []).find(item => item.id === nodeId);
  return node ? isMockNode(node) : false;
}

// 演示节点提示文案（stage 51-3）：显式指定 mock 节点且设备种类为 cuda
// 时提示该作业将跑在演示节点上、结果为演示数据；只提示、不拦截，
// 不改创建口径；其他情形返回空串。
export function mockNodeHintText(nodes, nodeId, deviceKind) {
  return deviceKind === "cuda" && isMockNodeId(nodes, nodeId)
    ? "该作业将跑在演示节点上，结果为演示数据。" : "";
}

// 创建表单里的演示节点提示联动（stage 51-3）：按表单当前设备种类与所选
// 节点刷新提示显隐；表单里没有提示元素时不做任何事。
export function syncMockNodeHint(form, nodes) {
  const hint = form?.querySelector("[data-mock-node-hint]");
  if (!hint) return;
  const deviceKind = form.elements.namedItem("device_kind")?.value || "";
  const nodeId = form.elements.namedItem("node_id")?.value || "";
  const text = mockNodeHintText(nodes, nodeId, deviceKind);
  hint.hidden = !text;
  if (text) hint.textContent = text;
}

export function nodeOptions(nodes, jobKind, deviceKind, selected = "", keepSelection = true) {
  const dedicated = jobKind === "service" ? "inference" : "train_eval";
  const choices = [["", "自动选择"]];
  for (const node of nodes) {
    if (node.devices?.some(device => device.kind === deviceKind &&
      (device.selectable ?? (node.approved && !node.revoked && device.present)) &&
      (!device.purpose || device.purpose === "shared" || device.purpose === dedicated))) {
      choices.push([node.id, node.name]);
    }
  }
  if (keepSelection && selected && !choices.some(([id]) => id === selected)) {
    const name = nodes.find(node => node.id === selected)?.name || "原节点";
    choices.push([selected, `${name}（不可选）`]);
  }
  return options(choices, selected);
}

export function syncResourceNodes(deviceField, nodes) {
  const nodeField = deviceField.form?.elements.namedItem("node_id");
  if (nodeField) nodeField.innerHTML = nodeOptions(nodes, deviceField.dataset.resourceKind, deviceField.value, nodeField.value, false);
}
