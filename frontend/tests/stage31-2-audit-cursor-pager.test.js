// Stage 31-2 审计列表页改游标分页防重漏（29-5 残留）：管理端目录审计列表
// 改走游标翻页器（cursorPager，无 total、无总页数），加载时只在第 2 页及
// 以后带游标，翻页按钮走 audit-page 动作（下一页入栈、上一页出栈）。
import test from "node:test";
import assert from "node:assert/strict";
import { cursorPager } from "../live/components.js";
import { loadManagement, renderManagement } from "../live/administration.js";

const CURSOR = "MjAyNi0xMS0xNlQxNjowMDowMCswMDowMHxldnRfYWJj";

test("游标翻页器：无 total、无总页数；第 1 页上一页禁用，下一页带游标", () => {
  const html = cursorPager({ page: 1, page_size: 20, next_cursor: CURSOR, has_more: true });
  assert.ok(!html.includes("共 "), "游标分页不做全量计数，不应显示总数");
  assert.ok(html.includes("每页 20 条"));
  assert.ok(html.includes("第 1 页"));
  assert.ok(html.includes(`data-action="audit-page" data-id="prev" disabled`), "第 1 页上一页应禁用");
  assert.ok(html.includes(`data-action="audit-page" data-id="${CURSOR}"`), "下一页应带后端返回的游标");
  assert.ok(!html.includes(`data-id="${CURSOR}" disabled`), "有下一页时下一页不应禁用");
});

test("游标翻页器：末页下一页禁用，上一页可用", () => {
  const html = cursorPager({ page: 3, page_size: 20, next_cursor: null, has_more: false });
  assert.ok(html.includes("第 3 页"));
  assert.ok(html.includes(`data-action="audit-page" data-id="prev"`));
  assert.ok(!html.includes(`data-id="prev" disabled`), "第 3 页上一页不应禁用");
  assert.ok(html.includes(`data-action="audit-page" data-id="" disabled`), "末页下一页应禁用");
});

test("审计列表页用游标翻页器，不用偏移翻页器", () => {
  const ctx = {
    path: "/admin/audit", page: 1, q: "", params: new URLSearchParams(),
    workspaces: [{ id: "ws_1", name: "研发空间" }],
    session: { user: { id: "usr_1", display_name: "管理员" } },
    access: { actions: [] },
    data: { data: [], pagination: { page: 1, page_size: 20, next_cursor: CURSOR, has_more: true } },
  };
  const html = renderManagement(ctx);
  assert.ok(html.includes("第 1 页"), "审计列表应渲染游标翻页器");
  assert.ok(!html.includes("共 "), "审计列表不应显示总数");
});

test("加载审计列表：第 1 页不带游标且清空上一页栈；第 2 页及以后带游标", async () => {
  const calls = [];
  const api = { async request(path) { calls.push(path); return { data: [], pagination: {} }; } };
  const ctx = { path: "/admin/audit", page: 1, q: "", params: new URLSearchParams(),
                auditCursors: ["stale"], workspaces: [] };
  await loadManagement(api, ctx, undefined);
  assert.ok(!calls[0].includes("cursor="), "第 1 页不应带游标");
  assert.ok(calls[0].includes("page=1"), "无游标时按第 1 页取数");
  assert.deepEqual(ctx.auditCursors, [], "回到第 1 页应清空上一页栈");
  calls.length = 0;
  const page2 = { path: "/admin/audit", page: 2, q: "",
                  params: new URLSearchParams(`cursor=${CURSOR}&page=2`),
                  auditCursors: [null], workspaces: [] };
  await loadManagement(api, page2, undefined);
  assert.ok(calls[0].includes(`cursor=${encodeURIComponent(CURSOR)}`), "第 2 页应带 URL 的游标");
  assert.ok(calls[0].includes("page=2"));
  assert.deepEqual(page2.auditCursors, [null], "带游标加载时上一页栈应保留");
});

test("点击翻页走 audit-page：下一页入栈并带游标进下一页，上一页出栈回前一页", async () => {
  const handlers = {};
  const navigations = [];
  globalThis.document = {
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelector() { return null; },
    createElement() { return {}; },
    getElementById() { return null; },
  };
  globalThis.location = { hash: "#/admin/audit?page=1" };
  const { installEvents } = await import("../live/events.js");
  const ctx = { ui: {}, page: 1, params: new URLSearchParams("page=1"),
                auditCursors: [], workspace: { id: "ws1" },
                session: { user: { id: "u1" } }, access: { actions: [] }, data: {} };
  installEvents({
    api: { async request() { return { data: {} }; } },
    ctx, load: async () => {}, render: () => {}, persist: () => {},
    navigate: path => { navigations.push(path); }, toast: () => {},
    openModal: () => {}, closeModal: () => {},
  });
  const click = id => handlers.click({ target: { closest: () => ({
    dataset: { action: "audit-page", id }, disabled: false, textContent: "",
  }) } });
  await click(CURSOR);
  assert.equal(navigations.length, 1);
  assert.ok(navigations[0].includes(`cursor=${encodeURIComponent(CURSOR)}`), "下一页应带游标");
  assert.ok(navigations[0].includes("page=2"), "下一页页码应 +1");
  assert.deepEqual(ctx.auditCursors, [null], "从第 1 页出发入栈 null");
  // 模拟进入第 2 页后点上一页：出栈回到第 1 页，不带游标。
  ctx.page = 2;
  ctx.params = new URLSearchParams(`cursor=${CURSOR}&page=2`);
  globalThis.location.hash = "#/admin/audit?cursor=" + encodeURIComponent(CURSOR) + "&page=2";
  await click("prev");
  assert.equal(navigations.length, 2);
  assert.ok(!navigations[1].includes("cursor="), "回到第 1 页不应带游标");
  assert.ok(navigations[1].includes("page=1"));
  assert.deepEqual(ctx.auditCursors, [], "上一页应出栈");
  // 栈空时点上一页仍回第 1 页（不带游标）。
  await click("prev");
  assert.equal(navigations.length, 3);
  assert.ok(navigations[2].includes("page=1"));
});
