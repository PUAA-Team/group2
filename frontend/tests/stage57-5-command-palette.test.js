// Stage 57-5 命令面板（57 方向第五个新功能）：Ctrl/⌘ K 唤起，输入即筛，
// ↑↓ 选择、回车执行、Esc 关闭；命令全部是已有页面跳转，管理端命令只对
// 管理员可见，快捷操作只列有权限的。
import test from "node:test";
import assert from "node:assert/strict";
import { clampSelected, commandPaletteDialog, filterCommands, paletteCommands, paletteListHtml } from "../live/command-palette.js";
import { ASSET_VERSION } from "../live/ui/version.js";

const memberCtx = { session: { user: { id: "u1", display_name: "成员", is_admin: false } }, access: { actions: [] } };
const writerCtx = { session: { user: { id: "u1", display_name: "成员", is_admin: false } }, access: { actions: ["training.write", "datasets.write", "training.read"] } };
const adminCtx = { session: { user: { id: "u1", display_name: "管理员", is_admin: true } }, access: { actions: ["training.write", "datasets.write", "training.read"] } };

test("命令清单：导航命令来自侧栏分组，管理端命令只对管理员可见", () => {
  const member = paletteCommands(memberCtx);
  assert.equal(member.length, 13, "侧栏 5 组共 13 个导航命令，无权限时无快捷操作");
  assert.ok(member.every(command => command.group !== "管理端"), "非管理员不应看到管理端命令");
  assert.ok(member.some(command => command.label === "工作台" && command.href === "/home"), "工作台应在清单里");
  assert.ok(member.some(command => command.label === "资源监控" && command.group === "概览"), "分组应取侧栏组名");
  const admin = paletteCommands(adminCtx);
  assert.equal(admin.length, 26, "管理员：13 导航 + 10 管理端 + 3 快捷操作");
  assert.ok(admin.some(command => command.label === "会话管理" && command.href === "/admin/sessions"), "管理端命令应在清单里");
});

test("命令清单：快捷操作只列有权限的", () => {
  assert.equal(paletteCommands(writerCtx).length, 16, "有 training/datasets 权限时多 3 个快捷操作");
  assert.ok(paletteCommands(writerCtx).some(command => command.label === "新建训练任务" && command.href === "/train/new"), "新建训练任务应直达向导路由");
  assert.ok(paletteCommands(writerCtx).some(command => command.label === "导入数据集" && command.href === "/datasets/new"), "导入数据集应直达导入页");
  assert.ok(paletteCommands(writerCtx).some(command => command.label === "作业对比" && command.href === "/runs/compare"), "作业对比应直达对比页");
  const readOnly = paletteCommands({ ...memberCtx, access: { actions: ["training.read"] } });
  assert.equal(readOnly.filter(command => command.group === "快捷操作").length, 1, "只有 training.read 时快捷操作只剩作业对比");
});

test("筛选：空查询返回全部，子串匹配标签/分组/关键词/路径，无匹配为空", () => {
  const commands = paletteCommands(adminCtx);
  assert.equal(filterCommands(commands, "").length, commands.length, "空查询应返回全部");
  assert.equal(filterCommands(commands, "   ").length, commands.length, "纯空白查询应返回全部");
  const training = filterCommands(commands, "训练");
  assert.ok(training.some(command => command.label === "训练项目") && training.some(command => command.label === "训练任务"), "应命中训练项目与训练任务");
  assert.ok(training.some(command => command.label === "新建训练任务"), "应命中快捷操作新建训练任务");
  assert.ok(!training.some(command => command.label === "数据集"), "不应命中无关命令");
  assert.ok(filterCommands(commands, "SESSIONS").some(command => command.href === "/admin/sessions"), "应按路径关键词匹配且不区分大小写");
  assert.deepEqual(filterCommands(commands, "不存在的命令"), [], "无匹配时应为空数组");
  assert.notEqual(filterCommands(commands, "训练"), commands, "筛选应返回新数组，不改原清单");
});

test("选中序号夹取：越界夹到两端，无结果为 -1", () => {
  assert.equal(clampSelected(0, 0), -1, "无结果时选中为 -1");
  assert.equal(clampSelected(99, 3), 2, "超上限夹到末尾");
  assert.equal(clampSelected(-5, 3), 0, "负数夹到开头");
  assert.equal(clampSelected(NaN, 3), 0, "非数字回落到开头");
  assert.equal(clampSelected(1, 3), 1, "有效序号不变");
});

test("列表渲染：按分组出标题，首项高亮，无结果给空态，标签转义", () => {
  const html = paletteListHtml(paletteCommands(memberCtx), 0);
  assert.ok(html.includes('<div class="command-palette-group">概览</div>'), "应有分组标题");
  assert.ok(html.includes('class="command-palette-item is-active"'), "首项应高亮");
  assert.ok(html.includes('data-action="command-palette-run" data-id="/home"'), "命令项应带执行动作与跳转地址");
  assert.ok(html.includes('role="option" aria-selected="true"'), "选中项应标注 aria-selected");
  assert.equal(paletteListHtml([], 0), '<div class="command-palette-empty">没有匹配的命令或内容</div>', "无结果应给空态（57-6 起含搜索直达，文案随之改）");
  const escaped = paletteListHtml([{ label: "<script>alert(1)</script>", group: "分组", href: "/home", keywords: "" }], 0);
  assert.ok(!escaped.includes("<script>"), "标签里的标记应转义");
  assert.ok(escaped.includes("&lt;script&gt;"), "转义后应为实体");
});

test("弹窗渲染：含搜索框与列表容器、页脚快捷键提示，且为只读弹窗", () => {
  const dialog = commandPaletteDialog({}, memberCtx);
  assert.equal(dialog.readOnly, true, "命令面板无提交按钮，应为只读弹窗");
  assert.ok(dialog.fields.includes('data-command-palette-input'), "应有搜索输入框");
  assert.ok(dialog.fields.includes('placeholder="输入命令，或作业 / 数据集 / 模型 / 训练项目 / 计算节点 / 数据处理任务 / 标注批次名称…"'), "输入框应有中文提示（57-6 起说明可搜三类内容，57-8 起四类，61-5 起七类）");
  assert.ok(dialog.fields.includes('data-command-palette-list'), "应有列表容器");
  assert.ok(dialog.fields.includes("Ctrl/⌘ K 打开"), "页脚应写快捷键提示");
  assert.ok(dialog.fields.includes("工作台"), "空查询时列表应含全部命令");
  const filtered = commandPaletteDialog({ query: "训练", selected: 0 }, memberCtx);
  assert.ok(filtered.fields.includes("训练任务"), "带查询词时列表应只含匹配命令");
  // 57-6 起占位文案与页脚也含“数据集”三字，否定断言只看列表段（输入框
  // 之后、页脚之前），不看整段 fields。
  const listPart = filtered.fields.split("data-command-palette-list")[1].split("command-palette-footer")[0];
  assert.ok(!listPart.includes("数据集"), "带查询词时列表不应含无关命令");
});

async function installWithSpies(modal) {
  const handlers = {};
  const navigations = [];
  const opened = [];
  let closed = 0;
  const list = { innerHTML: "" };
  const ctx = { ui: { modal }, session: { user: { id: "u1", is_admin: false } }, access: { actions: ["training.write", "datasets.write", "training.read"] }, workspace: { id: "ws1" }, data: {} };
  globalThis.document = {
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelector(selector) {
      if (selector === '[role="dialog"]') return ctx.ui.modal ? {} : null;
      if (selector === "[data-command-palette-list]") return list;
      return null;
    },
    createElement() { return {}; },
    getElementById() { return null; },
  };
  globalThis.location = { hash: "#/home" };
  const { installEvents } = await import("../live/events.js");
  installEvents({
    api: { async request() { return { data: {} }; } },
    ctx, load: async () => {}, render: () => {}, persist: () => {},
    navigate: dest => navigations.push(dest), toast: () => {},
    openModal: kind => { opened.push(kind); ctx.ui.modal = { kind, query: "", selected: 0 }; },
    closeModal: () => { closed++; ctx.ui.modal = null; },
  });
  return { handlers, navigations, opened, get closed() { return closed; }, list, ctx };
}

const keyEvent = (key, target, extra = {}) => ({ key, target, preventDefault() {}, ...extra });

test("Ctrl+K 唤起命令面板，输入框内打字时不触发，未登录时不打开", async () => {
  const { handlers, opened } = await installWithSpies(null);
  handlers.keydown(keyEvent("k", { tagName: "BODY" }, { ctrlKey: true }));
  assert.deepEqual(opened, ["command-palette"], "Ctrl+K 应打开命令面板");
  const { handlers: inputHandlers, opened: opened2 } = await installWithSpies(null);
  inputHandlers.keydown(keyEvent("k", { tagName: "INPUT" }, { ctrlKey: true }));
  assert.deepEqual(opened2, [], "在输入框里按 Ctrl+K 不应打开（避免抢输入）");
});

test("命令面板打开时再按 Ctrl+K 应关闭", async () => {
  const { handlers, opened, ctx } = await installWithSpies({ kind: "command-palette", query: "", selected: 0 });
  assert.ok(ctx.ui.modal, "前置条件：面板已打开");
  handlers.keydown(keyEvent("K", { tagName: "BODY" }, { metaKey: true }));
  assert.equal(ctx.ui.modal, null, "再按一次应关闭面板");
  assert.deepEqual(opened, [], "关闭不应再打开");
});

test("输入即筛列表，只改列表 DOM，不导航", async () => {
  const { handlers, navigations, list, ctx } = await installWithSpies({ kind: "command-palette", query: "", selected: 0 });
  const target = { matches: selector => selector === "[data-command-palette-input]", dataset: {}, value: "训练", closest: () => null, form: null };
  handlers.input({ target });
  assert.equal(ctx.ui.modal.query, "训练", "查询词应记在 modal 上");
  assert.equal(ctx.ui.modal.selected, 0, "筛选后选中应回到首项");
  assert.ok(list.innerHTML.includes("训练任务"), "列表应只含匹配命令");
  assert.ok(!list.innerHTML.includes("数据集"), "列表不应含无关命令");
  assert.deepEqual(navigations, [], "输入筛选不应导航");
});

test("↑↓ 移动选中，回车执行当前选中命令并关闭面板", async () => {
  const { handlers, navigations, list, ctx } = await installWithSpies({ kind: "command-palette", query: "", selected: 0 });
  const input = { matches: selector => selector === "[data-command-palette-input]" };
  handlers.keydown(keyEvent("ArrowDown", input));
  assert.equal(ctx.ui.modal.selected, 1, "下移应选中第 2 项");
  assert.ok(list.innerHTML.includes('data-id="/space"'), "列表高亮应移到用户空间");
  handlers.keydown(keyEvent("ArrowUp", input));
  assert.equal(ctx.ui.modal.selected, 0, "上移应回到首项");
  handlers.keydown(keyEvent("ArrowUp", input));
  assert.equal(ctx.ui.modal.selected, 0, "已到首项时上移应夹住不动");
  handlers.keydown(keyEvent("Enter", input));
  assert.equal(ctx.ui.modal, null, "回车执行后应关闭面板");
  assert.deepEqual(navigations, ["/home"], "回车应导航到选中命令的页面");
});

test("点击命令项应关闭面板并导航", async () => {
  const { handlers, navigations, ctx } = await installWithSpies({ kind: "command-palette", query: "", selected: 0 });
  const button = { dataset: { action: "command-palette-run", id: "/datasets" }, disabled: false, form: null };
  await handlers.click({ target: { closest: () => button } });
  assert.equal(ctx.ui.modal, null, "点击后应关闭面板");
  assert.deepEqual(navigations, ["/datasets"], "点击应导航到该命令页面");
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage61-5", () => {
  assert.equal(ASSET_VERSION, "stage61-5");
});
