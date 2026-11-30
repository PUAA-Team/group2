// Stage 31-4 会话页用户搜索框改实时搜索（25-2/27-2 残留）：搜索框改走
// input 事件 300ms 防抖实时搜索，复用已有 user_q 搜索与分页参数；下拉
// 仍只加载第一页并保留超量提示；change 事件（回车/失焦）不再触发它。
import test from "node:test";
import assert from "node:assert/strict";
import { renderSessions } from "../live/pages/admin.js";

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const sessions = [
  { id: "ses_1", user_id: "usr_1", user_account: "owner", user_display_name: "管理员",
    created_at: "2026-11-27T08:00:00Z", last_active_at: "2026-11-27T09:30:00Z",
    expires_at: "2026-11-28T08:00:00Z", client_ip: "127.0.0.1",
    client_agent: "Mozilla/5.0 (Macintosh) Chrome/143.0", current: true },
];
const users = [
  { id: "usr_1", account: "owner", display_name: "管理员" },
  { id: "usr_2", account: "member", display_name: "成员" },
];
const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              params: new URLSearchParams(), q: "",
              sessionUsers: users, sessionUsersTotal: 2, selectedSessionUser: null,
              data: { data: sessions, pagination: { page: 1, page_size: 20, total: 1 } } };

test("搜索框改走 data-live-filter，不再挂 data-query-filter；回显与超量提示不变", () => {
  const html = renderSessions({ ...ctx, params: new URLSearchParams("user_q=member") });
  assert.ok(html.includes('data-live-filter="user_q"'), "搜索框应走实时搜索标记");
  assert.ok(!html.includes('data-query-filter="user_q"'), "搜索框不应再走 change 事件");
  assert.ok(html.includes('value="member"'), "搜索输入框应回显当前搜索词");
  assert.ok(html.includes('data-query-filter="user_id"'), "用户筛选下拉仍走 change 事件");
  const over = renderSessions({ ...ctx, sessionUsers: users, sessionUsersTotal: 25 });
  assert.ok(over.includes("仅显示前 2 个匹配用户，继续输入可缩小范围"), "超量提示应保留");
});

async function installWithSpies() {
  const handlers = {};
  const navigations = [];
  globalThis.document = {
    addEventListener(type, fn) { handlers[type] = fn; },
    querySelector() { return null; },
    createElement() { return {}; },
    getElementById() { return null; },
  };
  globalThis.location = { hash: "#/admin/sessions" };
  const { installEvents } = await import("../live/events.js");
  installEvents({
    api: { async request() { return { data: {} }; } },
    ctx: { ui: {}, workspace: { id: "ws1" }, session: { user: { id: "u1" } }, access: { actions: [] }, data: {} },
    load: async () => {}, render: () => {}, persist: () => {},
    navigate: dest => navigations.push(dest), toast: () => {}, openModal: () => {}, closeModal: () => {},
  });
  return { handlers, navigations };
}

const liveTarget = value => ({
  matches: selector => selector === "[data-live-filter]",
  dataset: { liveFilter: "user_q" },
  value, closest: () => null, form: null,
});

test("输入后 300ms 防抖触发搜索，连续输入只发一次，清空时清掉 user_q", async () => {
  const { handlers, navigations } = await installWithSpies();
  handlers.input({ target: liveTarget("m") });
  await sleep(100);
  handlers.input({ target: liveTarget("me") });
  await sleep(100);
  assert.equal(navigations.length, 0, "防抖期内不应发请求");
  await sleep(300);
  assert.deepEqual(navigations, ["/admin/sessions?user_q=me&page=1"], "防抖后只应按最后一次输入发一次搜索");
  handlers.input({ target: liveTarget("") });
  await sleep(350);
  assert.equal(navigations[1], "/admin/sessions?page=1", "清空输入应清掉 user_q 参数（page=1 仍保留）");
  assert.ok(!navigations[1].includes("user_q"), "清空后 URL 不应再带 user_q");
});

test("change 事件不再触发该输入框的搜索，不与防抖重复导航", async () => {
  const { handlers, navigations } = await installWithSpies();
  handlers.change({ target: liveTarget("me") });
  await sleep(50);
  assert.equal(navigations.length, 0, "回车/失焦的 change 不应再发一次搜索");
});
