// 弹窗 item 深拷贝（hotfix：structuredClone 无法克隆 Vue reactive Proxy）。
//
// 根因：生产跑的是 Vue 前端（`/` 优先提供 frontend/web/dist），store 的
// ctx 是 reactive()，所有经 openModal 打开的弹窗拿到的 item 都是 reactive
// Proxy（或内含嵌套 Proxy，例如 `{ ...user, access }` 展开后嵌套值仍是
// Proxy）。直接 structuredClone(item) 会抛
// `DataCloneError: #<Object> could not be cloned`，且所有走 openModal 的
// 功能都中招。原生 live 应用的 ctx 是普通对象，本身不受影响，但 live 的
// 动作模块同样被 Vue 应用复用，故两端共用本函数。
//
// 做法：先把值递归“拍平”为普通对象/数组（读属性时顺带穿过 Proxy，
// 不依赖 vue 的 toRaw，两端可共用），再走 structuredClone；
// 万一仍有不可克隆值（如函数），回落到 JSON 往返，不让弹窗直接炸掉。
export function cloneModalItem(item) {
  if (item === null || typeof item !== "object") return item;
  try {
    return structuredClone(plainify(item));
  } catch {
    return JSON.parse(JSON.stringify(item));
  }
}

// 把值递归重建成普通对象/数组：普通对象与数组按可枚举键重建，
// Date/Map/Set 等内置对象原样留给 structuredClone 处理；
// 循环引用用 WeakMap 保持同一引用关系。
function plainify(value, seen = new WeakMap()) {
  if (value === null || typeof value !== "object") return value;
  if (seen.has(value)) return seen.get(value);
  if (Array.isArray(value)) {
    const out = [];
    seen.set(value, out);
    for (const item of value) out.push(plainify(item, seen));
    return out;
  }
  const proto = Object.getPrototypeOf(value);
  if (proto !== Object.prototype && proto !== null) return value;
  const out = {};
  seen.set(value, out);
  for (const key of Object.keys(value)) out[key] = plainify(value[key], seen);
  return out;
}
