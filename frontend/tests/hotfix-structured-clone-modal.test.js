// Hotfix 回归：openModal 弹窗深拷贝报
// `Failed to execute 'structuredClone' on 'Window': #<Object> could not be cloned`。
//
// 根因：生产跑的是 Vue 前端，store 的 ctx 是 reactive()，经 openModal 打开
// 弹窗的 item 都是 reactive Proxy（或内含嵌套 Proxy），structuredClone
// 无法克隆 Proxy。`frontend/live/modal-clone.js` 的 cloneModalItem 先把值
// 拍平为普通对象/数组再 structuredClone，两端 openModal 共用。
//
// 本文件用仓库自带的 Vue（与生产打包同一版本）复现生产场景断言。
import test from "node:test";
import assert from "node:assert/strict";
import { reactive, isProxy } from "../web/node_modules/vue/dist/vue.runtime.esm-bundler.js";
import { cloneModalItem } from "../live/modal-clone.js";

// 生产场景：reactive ctx 里取出的作业行（嵌套对象 + Date）。
function reactiveRow() {
  const ctx = reactive({
    data: {
      rows: [
        {
          id: "job-1",
          name: "训练作业",
          meta: { tag: "x", deep: { y: 2 } },
          when: new Date("2026-01-02T03:04:05Z"),
        },
      ],
    },
  });
  return { ctx, row: ctx.data.rows[0] };
}

test("复现生产报错：structuredClone 无法克隆 reactive Proxy", () => {
  const { row } = reactiveRow();
  assert.equal(isProxy(row), true);
  assert.throws(() => structuredClone(row), /could not be cloned/);
  // 嵌套 Proxy 同样失败：这是 `{ ...row }` 展开后仍会遇到的情况，
  // 只对顶层 toRaw 的修法修不掉它。
  assert.equal(isProxy(row.meta), true);
  assert.throws(() => structuredClone({ ...row }), /could not be cloned/);
});

test("cloneModalItem：reactive 行不抛错、结果是普通对象、内容一致", () => {
  const { row } = reactiveRow();
  const copy = cloneModalItem(row);
  assert.equal(isProxy(copy), false);
  assert.equal(isProxy(copy.meta), false);
  assert.equal(isProxy(copy.meta.deep), false);
  assert.deepEqual(JSON.parse(JSON.stringify(copy)), {
    id: "job-1",
    name: "训练作业",
    meta: { tag: "x", deep: { y: 2 } },
    when: "2026-01-02T03:04:05.000Z",
  });
  // Date 走 structuredClone，原样保留类型与时刻。
  assert.equal(copy.when instanceof Date, true);
  assert.equal(copy.when.toISOString(), "2026-01-02T03:04:05.000Z");
});

test("cloneModalItem：展开后的对象（含嵌套 Proxy）同样不抛错", () => {
  const { row } = reactiveRow();
  const copy = cloneModalItem({ ...row, extra: "e" });
  assert.equal(copy.extra, "e");
  assert.equal(copy.meta.deep.y, 2);
  assert.equal(isProxy(copy.meta), false);
});

test("cloneModalItem：深拷贝独立，改副本不污染原对象", () => {
  const { ctx, row } = reactiveRow();
  const copy = cloneModalItem(row);
  copy.meta.deep.y = 999;
  copy.name = "改过";
  assert.equal(ctx.data.rows[0].meta.deep.y, 2);
  assert.equal(ctx.data.rows[0].name, "训练作业");
  assert.equal(copy.meta.deep.y, 999);
});

test("cloneModalItem：普通 JSON 对象与空值保持原行为", () => {
  assert.deepEqual(cloneModalItem({ a: [1, { b: 2 }] }), { a: [1, { b: 2 }] });
  assert.equal(cloneModalItem(null), null);
  assert.equal(cloneModalItem(undefined), undefined);
  assert.equal(cloneModalItem("x"), "x");
});

test("cloneModalItem：含函数的对象回落到 JSON，不抛错", () => {
  const copy = cloneModalItem({ a: 1, fn: () => 2 });
  assert.deepEqual(copy, { a: 1 });
});

test("cloneModalItem：循环引用的 reactive 对象不抛错", () => {
  const circ = reactive({ a: 1 });
  circ.self = circ;
  const copy = cloneModalItem(circ);
  assert.equal(copy.a, 1);
  assert.equal(copy.self, copy);
});
