// 防抖输入框导航后焦点恢复（stage 39-2，31-4/32-2/32-4 残留；stage 40-1：
// 用户在数据加载完成前已点到别的控件时不抢焦点，见 restoreFocus；
// stage 51-2：加载态渲染不恢复，等数据渲染完成后再试一次，见 restoreFocus）。
//
// 三处走 input 事件 300ms 防抖 + URL 导航的输入框（会话页用户搜索、
// 宽限期自定义天数、清理批大小自定义数量），导航触发 load()/render()
// 重建 DOM，输入框被销毁后焦点丢失。导航前把目标选择器与光标位置记在
// ctx.ui.focusRestore 上（savePreferences 只存已知偏好键，不会落盘），
// 重建后按同一口径恢复焦点与光标位置；live/ 与 Vue 两处渲染入口共用
// 这两个函数（见 app.js render() 与 web/src/stores/app.ts triggerRender）。
export function rememberFocus(ctx, selector, target) {
  ctx.ui.focusRestore = {
    selector,
    cursor: target.selectionStart ?? target.value?.length ?? 0,
    path: ctx.path,
  };
}

export function restoreFocus(ctx, root) {
  const saved = ctx.ui?.focusRestore;
  if (!saved) return false;
  if (ctx.path !== saved.path) { ctx.ui.focusRestore = null; return false; }
  // stage 51-2（39-2 残留）：加载态渲染不恢复——会话页等页面的筛选输入框
  // 在加载态就已渲染，此时恢复会被随后数据渲染重建 DOM 冲掉，描述符又已
  // 清除，数据渲染完成后再无恢复机会；描述符保留，等数据渲染（loading
  // 为 false）时再试一次。仍只恢复一次：数据渲染时恢复成功即清除描述符，
  // 用户已点到别的控件时按 40-1 口径丢弃、不再拉回。
  if (ctx.loading) return false;
  const el = root.querySelector(saved.selector);
  if (!el) return false; // 加载态渲染尚无该元素，留待数据渲染后再恢复。
  ctx.ui.focusRestore = null;
  if (el.hidden) return false; // 非法值回落默认后自定义输入框已隐藏，无焦点可恢复。
  // stage 40-1（39-2 残留）：用户在数据加载完成前已点到别的控件时不抢
  // 焦点——只在当前焦点仍在 body 上（未点到任何控件）或仍在目标元素本身
  // 时恢复；已点到别的控件时丢弃描述符，不在下次渲染时再抢。root 可能是
  // #app 元素（live/app.js）、document 本身（web/src/stores/app.ts）或
  // 测试桩，activeElement 按此顺序取。
  const doc = root.ownerDocument || (root.activeElement !== undefined ? root : null)
    || (typeof document !== "undefined" ? document : null);
  const active = doc?.activeElement;
  if (active && active !== doc?.body && active !== el) return false;
  el.focus({ preventScroll: true });
  try {
    const pos = Math.min(saved.cursor ?? el.value.length, el.value.length);
    el.setSelectionRange(pos, pos);
  } catch { /* type=number 等输入框不支持选区，只恢复焦点。 */ }
  return true;
}
