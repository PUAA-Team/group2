// 命令面板（stage 57-5，57 方向第五个新功能）：Ctrl/⌘ K 唤起，输入即筛，
// ↑↓ 选择、回车执行、Esc 关闭。命令全部是已有页面的跳转（含 3 个快捷操作），
// 不新增接口、不改后端；管理端命令只对管理员可见，快捷操作只列有权限的。
// stage 57-6 扩展：输入作业/数据集/模型名称可搜索直达，复用已有列表接口
// （GET /jobs、/dataset-catalog、/model-catalog 的 q 搜索），仍不新增接口。
// stage 57-8 扩展：训练项目一路，复用已有 project-catalog 接口的 q 搜索。
import { ADMIN_NAV, NAV_GROUPS } from "./ui/ui.js?v=stage60-4";
import { can, e } from "./components.js?v=stage60-4";

// 搜索直达：查询词少于 2 字不发请求（单字命中太多、无意义）；每类最多 5 条。
export const SEARCH_MIN_LENGTH = 2;
export const SEARCH_PAGE_SIZE = 5;
const JOB_KINDS = [["train", "训练"], ["evaluate", "评估"], ["service", "服务"]];

// 快捷操作：已有入口的直达跳转（新建训练向导 /datasets/new 均为既有路由）。
const QUICK_ACTIONS = [
  { label: "新建训练任务", group: "快捷操作", href: "/train/new", keywords: "new train 新建训练", action: "training.write" },
  { label: "导入数据集", group: "快捷操作", href: "/datasets/new", keywords: "new import 导入数据", action: "datasets.write" },
  { label: "作业对比", group: "快捷操作", href: "/runs/compare", keywords: "compare 对比", action: "training.read" },
];

export function paletteCommands(ctx) {
  const commands = [];
  for (const group of NAV_GROUPS) {
    for (const [label, href] of group.children) commands.push({ label, group: group.label, href, keywords: href });
  }
  if (ctx.session?.user?.is_admin) {
    for (const [label, href] of ADMIN_NAV) commands.push({ label, group: "管理端", href, keywords: href });
  }
  for (const quick of QUICK_ACTIONS) {
    if (can(ctx, quick.action)) commands.push({ label: quick.label, group: quick.group, href: quick.href, keywords: quick.keywords });
  }
  return commands;
}

export function filterCommands(commands, query) {
  const q = String(query ?? "").trim().toLowerCase();
  if (!q) return [...commands];
  return commands.filter(command => `${command.label} ${command.group} ${command.keywords || ""} ${command.href}`.toLowerCase().includes(q));
}

// 选中序号夹取到有效范围（无结果时为 -1，调用方据此不执行）。
export function clampSelected(selected, count) {
  if (count <= 0) return -1;
  if (!Number.isFinite(selected)) return 0;
  return Math.min(Math.max(0, selected), count - 1);
}

export function paletteListHtml(commands, selected = 0) {
  if (!commands.length) return '<div class="command-palette-empty">没有匹配的命令或内容</div>';
  const active = clampSelected(selected, commands.length);
  let html = "", lastGroup = "";
  commands.forEach((command, index) => {
    if (command.group !== lastGroup) { html += `<div class="command-palette-group">${e(command.group)}</div>`; lastGroup = command.group; }
    html += `<button type="button" class="command-palette-item${index === active ? " is-active" : ""}" role="option" aria-selected="${index === active}" data-action="command-palette-run" data-id="${e(command.href)}"><span class="command-palette-label">${e(command.label)}</span><span class="command-palette-hint">${e(command.hint || command.group)}</span></button>`;
  });
  return html;
}

// 搜索直达（stage 57-6、57-8）：按名称查作业/数据集/模型/训练项目，各取前 5 条，
// 失败的一路静默跳过、不影响其他路；无工作空间或查询词过短时不发请求、返回空数组。
// stage 60-4：每路命中总数超过已取条数时，组尾追加一条“查看全部 N 个…”入口，
// 回车/点击跳转到对应列表页并带上 q 搜索词；总数取列表接口返回的 pagination.total，
// 接口未返回总数时不追加（不编造）。作业三路分属三个列表页（/runs、/evaluation、
// /services），总数与入口按 kind 各自计，不合并为一条。
// api 为 ApiClient（request(path, { signal })），行只取 id/name（作业另取 kind）。
export function viewAllEntry(total, shown, noun, group, hint, href) {
  if (!Number.isFinite(total) || total <= shown) return [];
  return [{ label: `查看全部 ${total} 个${noun}`, group, hint, href, keywords: noun }];
}

const JOB_LIST_PATHS = { train: "/runs", evaluate: "/evaluation", service: "/services" };
const JOB_NOUNS = { train: "训练作业", evaluate: "评估作业", service: "在线服务" };

export async function searchPaletteItems(api, workspaceId, query, signal) {
  const q = String(query ?? "").trim();
  if (!workspaceId || q.length < SEARCH_MIN_LENGTH) return [];
  const base = `/workspaces/${encodeURIComponent(workspaceId)}`;
  const encoded = encodeURIComponent(q);
  const jobs = JOB_KINDS.map(([kind, kindLabel]) => api.request(
    `${base}/jobs?kind=${kind}&q=${encoded}&page_size=${SEARCH_PAGE_SIZE}`, { signal })
    .then(result => {
      const rows = (result.data || []).map(row => ({
        label: row.name, group: "作业", hint: `作业 · ${kindLabel}`, href: `/runs/${row.id}`, keywords: row.name,
      }));
      return [...rows, ...viewAllEntry(result.pagination?.total, rows.length, JOB_NOUNS[kind],
        "作业", `作业 · ${kindLabel}`, `${JOB_LIST_PATHS[kind]}?q=${encoded}`)];
    }));
  const datasets = api.request(`${base}/dataset-catalog?q=${encoded}&page_size=${SEARCH_PAGE_SIZE}`, { signal })
    .then(result => {
      const rows = (result.data || []).map(row => ({
        label: row.name, group: "数据集", href: `/datasets/${row.id}`, keywords: row.name,
      }));
      return [...rows, ...viewAllEntry(result.pagination?.total, rows.length, "数据集",
        "数据集", undefined, `/datasets?q=${encoded}`)];
    });
  const models = api.request(`${base}/model-catalog?q=${encoded}&page_size=${SEARCH_PAGE_SIZE}`, { signal })
    .then(result => {
      const rows = (result.data || []).map(row => ({
        label: row.name, group: "模型", href: `/models/${row.id}`, keywords: row.name,
      }));
      return [...rows, ...viewAllEntry(result.pagination?.total, rows.length, "模型",
        "模型", undefined, `/models?q=${encoded}`)];
    });
  const projects = api.request(`${base}/project-catalog?q=${encoded}&page_size=${SEARCH_PAGE_SIZE}`, { signal })
    .then(result => {
      const rows = (result.data || []).map(row => ({
        label: row.name, group: "训练项目", href: `/projects/${row.id}`, keywords: row.name,
      }));
      return [...rows, ...viewAllEntry(result.pagination?.total, rows.length, "训练项目",
        "训练项目", undefined, `/projects?q=${encoded}`)];
    });
  const settled = await Promise.allSettled([...jobs, datasets, models, projects]);
  return settled.filter(entry => entry.status === "fulfilled").flatMap(entry => entry.value);
}

// 面板当前可见的全部条目：已筛命令在前、搜索结果在后；modal.searchResults
// 由输入防抖分支异步填入，未填时只有命令，键盘 ↑↓/回车与列表渲染共用此口径。
export function visiblePaletteItems(ctx, modal) {
  return [...filterCommands(paletteCommands(ctx), modal?.query || ""), ...(modal?.searchResults || [])];
}

export function commandPaletteDialog(modal, ctx) {
  const commands = paletteCommands(ctx);
  const query = modal.query || "";
  const filtered = filterCommands(commands, query);
  const selected = clampSelected(modal.selected ?? 0, filtered.length);
  return {
    title: "命令面板", readOnly: true,
    fields: `<div class="command-palette"><div class="field"><input class="input" data-command-palette-input type="text" placeholder="输入命令，或作业 / 数据集 / 模型 / 训练项目名称…" value="${e(query)}" autocomplete="off" /></div>` +
      `<div class="command-palette-list" data-command-palette-list role="listbox" aria-label="命令列表">${paletteListHtml(filtered, selected)}</div>` +
      `<p class="command-palette-footer">Ctrl/⌘ K 打开 · ↑↓ 选择 · 回车执行 · Esc 关闭 · 输入名称可搜索作业 / 数据集 / 模型 / 训练项目</p></div>`,
  };
}
