// Stage 51-2 焦点恢复在数据加载完成后再试一次（39-2 残留）：会话页等
// 页面的筛选输入框在加载态渲染里就已存在，restoreFocus 原先在加载态就
// 恢复焦点并清除描述符，随后数据渲染重建 DOM 后焦点丢失、再无恢复机会；
// 本轮加载态渲染不恢复、描述符保留，等数据渲染（loading 为 false）时再
// 试一次，仍只恢复一次，用户已点到别的控件时按 40-1 口径丢弃、不再拉回。
import test from "node:test";
import assert from "node:assert/strict";
import { restoreFocus } from "../live/focus-restore.js";

const body = { tagName: "BODY" };

const makeCtx = ({ loading = false, path = "/admin/sessions" } = {}) => ({
  loading,
  ui: { focusRestore: { selector: '[data-live-filter="user_q"]', cursor: 1, path } },
  path,
});

const makeRoot = ({ el, active }) => ({
  querySelector: selector => selector === '[data-live-filter="user_q"]' ? el : null,
  ownerDocument: { activeElement: active, body },
});

const makeEl = (focusCalls, selections) => ({
  hidden: false, value: "me",
  focus: opts => focusCalls.push(opts),
  setSelectionRange: (a, b) => selections.push([a, b]),
});

test("加载态渲染不恢复、描述符保留；数据渲染完成后恢复焦点与光标，且只恢复一次", () => {
  const ctx = makeCtx({ loading: true });
  const focusCalls = [], selections = [];
  const el = makeEl(focusCalls, selections);
  const root = makeRoot({ el, active: body });
  // 加载态渲染：输入框已在 DOM 里，但不恢复、不清除描述符。
  assert.equal(restoreFocus(ctx, root), false);
  assert.equal(focusCalls.length, 0, "加载态渲染不应恢复焦点");
  assert.ok(ctx.ui.focusRestore, "加载态渲染后描述符应保留，等数据渲染再试");
  // 数据渲染：loading 为 false，恢复焦点与光标，描述符清除。
  ctx.loading = false;
  assert.equal(restoreFocus(ctx, root), true);
  assert.deepEqual(focusCalls, [{ preventScroll: true }]);
  assert.deepEqual(selections, [[1, 1]]);
  assert.equal(ctx.ui.focusRestore, null, "恢复后描述符应清除，不重复抢焦点");
  // 再渲染一次也不再恢复。
  assert.equal(restoreFocus(ctx, root), false);
  assert.equal(focusCalls.length, 1, "只恢复一次");
});

test("加载态保留后、用户已点到别的控件时，数据渲染后不恢复、描述符丢弃", () => {
  const ctx = makeCtx({ loading: true });
  const focusCalls = [], selections = [];
  const el = makeEl(focusCalls, selections);
  const other = { tagName: "BUTTON" };
  assert.equal(restoreFocus(ctx, makeRoot({ el, active: body })), false);
  assert.ok(ctx.ui.focusRestore, "加载态渲染后描述符应保留");
  // 数据加载完成前用户点到别的控件：数据渲染时不抢焦点，描述符丢弃。
  ctx.loading = false;
  assert.equal(restoreFocus(ctx, makeRoot({ el, active: other })), false);
  assert.equal(focusCalls.length, 0, "不应把焦点从用户点到的控件上拉回输入框");
  assert.equal(ctx.ui.focusRestore, null, "描述符应丢弃，不在下次渲染时再抢焦点");
});
