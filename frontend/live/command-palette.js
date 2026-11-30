// 命令面板（stage 57-5，57 方向第五个新功能）：Ctrl/⌘ K 唤起，输入即筛，
// ↑↓ 选择、回车执行、Esc 关闭。命令全部是已有页面的跳转（含 3 个快捷操作），
// 不新增接口、不改后端；管理端命令只对管理员可见，快捷操作只列有权限的。
import { ADMIN_NAV, NAV_GROUPS } from "./ui/ui.js?v=stage57-5";
import { can, e } from "./components.js?v=stage57-5";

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
  if (!commands.length) return '<div class="command-palette-empty">没有匹配的命令</div>';
  const active = clampSelected(selected, commands.length);
  let html = "", lastGroup = "";
  commands.forEach((command, index) => {
    if (command.group !== lastGroup) { html += `<div class="command-palette-group">${e(command.group)}</div>`; lastGroup = command.group; }
    html += `<button type="button" class="command-palette-item${index === active ? " is-active" : ""}" role="option" aria-selected="${index === active}" data-action="command-palette-run" data-id="${e(command.href)}"><span class="command-palette-label">${e(command.label)}</span><span class="command-palette-hint">${e(command.group)}</span></button>`;
  });
  return html;
}

export function commandPaletteDialog(modal, ctx) {
  const commands = paletteCommands(ctx);
  const query = modal.query || "";
  const filtered = filterCommands(commands, query);
  const selected = clampSelected(modal.selected ?? 0, filtered.length);
  return {
    title: "命令面板", readOnly: true,
    fields: `<div class="command-palette"><div class="field"><input class="input" data-command-palette-input type="text" placeholder="输入命令或页面名称…" value="${e(query)}" autocomplete="off" /></div>` +
      `<div class="command-palette-list" data-command-palette-list role="listbox" aria-label="命令列表">${paletteListHtml(filtered, selected)}</div>` +
      `<p class="command-palette-footer">Ctrl/⌘ K 打开 · ↑↓ 选择 · 回车执行 · Esc 关闭</p></div>`,
  };
}
