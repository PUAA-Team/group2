import { btn, e, TASKS } from "./components.js?v=stage20a-2";

const searches = new WeakMap();
const selectedModels = new WeakMap();

export function versionFinder(kind, purpose) {
  const label = kind === "models" ? "模型版本" : "数据版本";
  return `<details class="version-finder" data-kind="${kind}" data-purpose="${purpose}">
    <summary>搜索全部${label}</summary>
    <div class="finder-search"><input class="input" type="search" maxlength="100" aria-label="搜索${label}"
      placeholder="${kind === "models" ? "模型名、版本号或 SHA256" : "数据集、文件名或版本号（如 v2）"}"/>${btn("搜索", "find-version", "1")}</div>
    <div data-found-versions aria-live="polite"></div></details>`;
}

export function currentModel(form, ctx) {
  const id = form.elements.model_version_id.value;
  return selectedModels.get(form)?.get(id) || ctx.data.options.models.find(row => row.id === id);
}

export function resetDatasetFinder(form) {
  const finder = form.querySelector('.version-finder[data-kind="datasets"]');
  if (!finder) return;
  searches.delete(finder);
  finder.querySelector("[data-found-versions]").replaceChildren();
  finder.open = false;
}

function versionLabel(row, models) {
  if (models) return `${row.name} / ${row.version} · ${TASKS[row.task_type]}`;
  const split = { train: "训练集", validation: "验证集", test: "测试集" }[row.provenance?.partition];
  return `${row.name} / v${row.number} · ${row.filename} · ${row.sample_count} 条${split ? " · " + split : ""}`;
}

export function finderResults({ data, pagination }, models) {
  if (!data.length) return '<p>没有匹配的版本</p>';
  const { page, total, page_size: size } = pagination;
  const pages = Math.ceil(total / size);
  return data.map(row => `<button type="button" data-action="pick-version" data-id="${e(row.id)}">${e(versionLabel(row, models))}</button>`).join("") +
    `<div class="heading-actions"><span>共 ${total} 条 · ${page} / ${pages}</span>${btn("上一页", "find-version", page - 1, "secondary", page <= 1)}${btn("下一页", "find-version", page + 1, "secondary", page >= pages)}</div>`;
}

export async function versionAction({ action, button, id, api, ctx }) {
  if (!["find-version", "pick-version"].includes(action)) return false;
  const finder = button.closest(".version-finder"), form = button.form;
  const { kind, purpose } = finder.dataset, models = kind === "models";
  const input = finder.querySelector("input"), output = finder.querySelector("[data-found-versions]");
  const task = purpose === "train" ? form.elements.task_type?.value || ctx.wizard?.values.task_type
    : models ? null : currentModel(form, ctx)?.task_type;
  if (action === "find-version") {
    const page = searches.get(finder)?.term === input.value ? Number(id) : 1;
    const query = new URLSearchParams({ kind, purpose, q: input.value, page, page_size: 8 });
    if (task) query.set("task_type", task);
    const state = { term: input.value, epoch: ctx.epoch };
    searches.set(finder, state);
    output.textContent = "正在搜索…";
    const current = () => finder.isConnected && state === searches.get(finder) && ctx.epoch === state.epoch;
    try {
      const result = await api.request(`/workspaces/${ctx.workspace.id}/job-versions?${query}`);
      if (current()) {
        state.rows = result.data;
        output.innerHTML = finderResults(result, models);
      }
    } catch (error) {
      if (current()) { output.textContent = "搜索失败，请重试"; throw error; }
    }
    return true;
  }
  const state = searches.get(finder);
  const row = state?.rows?.find(item => item.id === id);
  if (!row || state.epoch !== ctx.epoch || (task && row.task_type !== task)) return true;
  const select = form.elements[models ? "model_version_id" : "dataset_version_id"];
  if (form.dataset.form === "training-wizard") {
    const choices = ctx.data.options[kind];
    if (!choices.some(item => item.id === id)) choices.push(row);
  } else if (models) {
    // 弹窗中保留未提交的输入，不触发 Vue 重新生成整个表单。
    if (!selectedModels.has(form)) selectedModels.set(form, new Map());
    selectedModels.get(form).set(id, row);
  }
  if (![...select.options].some(option => option.value === id)) select.add(new Option(versionLabel(row, models), id));
  select.value = id;
  finder.open = false;
  select.dispatchEvent(new Event("change", { bubbles: true }));
  return true;
}

export function finderInput(input) {
  const finder = input.closest(".version-finder");
  if (!finder) return;
  searches.delete(finder);
  finder.querySelector("[data-found-versions]").replaceChildren();
}
