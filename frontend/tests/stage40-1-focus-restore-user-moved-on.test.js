// Stage 40-1 焦点恢复只在用户未点到别的控件时触发（39-2 残留）：导航前
// 记下的焦点恢复描述符，在重建后恢复前先看当前获得焦点的元素；用户在
// 数据加载完成前已点到别的控件时丢弃描述符、不把焦点拉回输入框。焦点
// 仍在 body 上（未点到任何控件）或仍在目标输入框本身时按原口径恢复。
import test from "node:test";
import assert from "node:assert/strict";
import { restoreFocus } from "../live/focus-restore.js";

const body = { tagName: "BODY" };

const makeCtx = (path = "/admin/sessions") => ({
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

test("用户已点到别的控件时不恢复焦点，描述符丢弃", () => {
  const ctx = makeCtx();
  const focusCalls = [], selections = [];
  const el = makeEl(focusCalls, selections);
  const other = { tagName: "BUTTON" };
  assert.equal(restoreFocus(ctx, makeRoot({ el, active: other })), false);
  assert.equal(focusCalls.length, 0, "不应把焦点从用户点到的控件上拉回输入框");
  assert.deepEqual(selections, [], "不应动光标位置");
  assert.equal(ctx.ui.focusRestore, null, "描述符应丢弃，不在下次渲染时再抢焦点");
});

test("焦点仍在 body 上时正常恢复焦点与光标", () => {
  const ctx = makeCtx();
  const focusCalls = [], selections = [];
  const el = makeEl(focusCalls, selections);
  assert.equal(restoreFocus(ctx, makeRoot({ el, active: body })), true);
  assert.deepEqual(focusCalls, [{ preventScroll: true }]);
  assert.deepEqual(selections, [[1, 1]]);
  assert.equal(ctx.ui.focusRestore, null, "恢复后描述符应清除，不重复抢焦点");
});

test("焦点仍在目标输入框本身时正常恢复", () => {
  const ctx = makeCtx();
  const focusCalls = [], selections = [];
  const el = makeEl(focusCalls, selections);
  assert.equal(restoreFocus(ctx, makeRoot({ el, active: el })), true);
  assert.deepEqual(focusCalls, [{ preventScroll: true }]);
  assert.deepEqual(selections, [[1, 1]]);
});
