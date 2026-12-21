import { options } from "./components.js?v=stage22a-sample-scroll-2";

export function nodeOptions(nodes, jobKind, deviceKind, selected = "", keepSelection = true, mock = false, gpuCount = 1) {
  const dedicated = jobKind === "service" ? "inference" : "train_eval";
  const choices = [["", "自动选择"]];
  for (const node of nodes) {
    if (Boolean(node.inventory?.is_mock) !== mock) continue;
    if ((node.devices || []).filter(device => device.kind === deviceKind &&
      (device.selectable ?? (node.approved && !node.revoked && device.present)) &&
      (!device.purpose || device.purpose === "shared" || device.purpose === dedicated)).length >= (mock ? gpuCount : 1)) {
      choices.push([node.id, node.name]);
    }
  }
  if (keepSelection && selected && !choices.some(([id]) => id === selected)) {
    const name = nodes.find(node => node.id === selected)?.name || "原节点";
    choices.push([selected, `${name}（不可选）`]);
  }
  return options(choices, selected);
}

// Display the stable hardware identifier supplied by the worker, not its mutable list position.
export function gpuOptions(nodes, nodeId, selected = "", minMemory = 0) {
  const choices = [["", "自动选择可用 GPU"]];
  for (const node of nodes) {
    if (node.inventory?.is_mock || (nodeId && node.id !== nodeId)) continue;
    for (const device of node.devices || []) {
      if (device.kind !== "cuda" || !device.selectable || (device.purpose && !["shared","train_eval"].includes(device.purpose)) ||
          Number(device.memory_mb || 0) < Number(minMemory)) continue;
      choices.push([device.id, `${node.name} · ${device.name} · ${device.hardware_id || device.id} · ${device.memory_mb} MiB`]);
    }
  }
  if (selected && !choices.some(([id]) => id === selected)) choices.push([selected, "原指定 GPU（当前不可选）"]);
  return options(choices, selected);
}

export function syncResourceNodes(deviceField, nodes) {
  const nodeField = deviceField.form?.elements.namedItem("node_id");
  if (nodeField) {
    const form = deviceField.form;
    const mock = form.elements.namedItem("mock_mode")?.value === "mock";
    const count = Number(form.elements.namedItem("gpu_count")?.value || 1);
    nodeField.innerHTML = nodeOptions(nodes, deviceField.dataset.resourceKind, deviceField.value, nodeField.value, false, mock, count);
  }
}
