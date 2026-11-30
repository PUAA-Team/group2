// Stage 32-5 清理失败记录持久化（31-3 残留）：清理失败清单记入
// storage.reconcile 审计事件详情，对账页进页时经 latest-failures
// 接口读回最近一次失败记录展示，刷新页面后仍可见，不再只依赖当次
// 会话内存；最近一次清理无失败时不显示“上次清理失败”分区。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { renderStorageReconcile, storageFailedFromLatest } from "../live/pages/admin.js";

const readSource = relative => readFileSync(new URL(relative, import.meta.url), "utf8");

const record = { workspace_id: "ws_1", failed: [
    { storage_key: "ws_1/artifacts/orphan-b.bin", error_type: "PermissionError", reason: "拒绝访问：文件被占用" },
  ], skipped_failed: [{ storage_key: "ws_1/artifacts/orphan-old.bin" }],
  deleted_count: 2, remaining_orphan_count: 1, reconciled_at: "2026-11-28T14:00:00+00:00" };

test("storageFailedFromLatest：有效记录映射为对账页的 storageFailed 形状", () => {
  const mapped = storageFailedFromLatest(record, "ws_1");
  assert.equal(mapped.workspace_id, "ws_1");
  assert.equal(mapped.failed.length, 1);
  assert.equal(mapped.failed[0].error_type, "PermissionError");
  assert.equal(mapped.skipped_failed.length, 1);
  assert.equal(mapped.deleted_count, 2);
  assert.equal(mapped.remaining_orphan_count, 1);
});

test("storageFailedFromLatest：无记录、无失败、空间不符时返回 null", () => {
  assert.equal(storageFailedFromLatest(null, "ws_1"), null);
  assert.equal(storageFailedFromLatest({ workspace_id: "ws_1", failed: [], skipped_failed: [] }, "ws_1"), null);
  assert.equal(storageFailedFromLatest({ workspace_id: "ws_1", failed: [] }, "ws_1"), null);
  assert.equal(storageFailedFromLatest(record, "ws_2"), null);
  assert.equal(storageFailedFromLatest({ workspace_id: "ws_1" }, "ws_1"), null);
});

test("storageFailedFromLatest：只有跳过失败时也返回记录（供弹窗默认跳过）", () => {
  const mapped = storageFailedFromLatest(
    { workspace_id: "ws_1", failed: [], skipped_failed: [{ storage_key: "ws_1/artifacts/x.bin" }] }, "ws_1");
  assert.equal(mapped.failed.length, 0);
  assert.equal(mapped.skipped_failed.length, 1);
});

test("对账页刷新后仍展示上次清理失败：storageFailed 只来自读回记录时分区出现", () => {
  // 刷新后的 ctx 是全新的：storageFailed 只能来自进页读回的
  // latest-failures 记录，不依赖清理当次会话内存。
  const ctx = { workspace: { id: "ws_1", name: "研发空间" },
    workspaces: [{ id: "ws_1", name: "研发空间" }], page: 1,
    storageReconcile: { orphan_count: 1, orphan_size_bytes: 10, missing_count: 0, skipped: [],
      orphans: [{ storage_key: "ws_1/artifacts/orphan-b.bin", size_bytes: 10 }], missing: [] },
    storageFailed: storageFailedFromLatest(record, "ws_1") };
  const html = renderStorageReconcile(ctx);
  assert.ok(html.includes("上次清理失败"), "读回记录后应显示上次清理失败分区");
  assert.ok(html.includes("PermissionError：拒绝访问：文件被占用"), "失败原因应附异常类型与原因摘要");
  assert.ok(html.includes("已跳过上次失败的 1 个文件"), "跳过的失败文件应单列说明");
  const empty = renderStorageReconcile({ ...ctx, storageFailed: null });
  assert.ok(!empty.includes("上次清理失败"), "无读回记录时不应显示该分区");
  const otherSpace = renderStorageReconcile({ ...ctx,
    storageFailed: storageFailedFromLatest(record, "ws_2") });
  assert.ok(!otherSpace.includes("上次清理失败"), "非当前空间的记录不应显示");
});

test("对账页加载入口进页即读回最近一次失败记录（源码级断言）", () => {
  const liveApp = readSource("../live/app.js");
  assert.ok(liveApp.includes("storage/reconcile/latest-failures"), "对账页进页应请求 latest-failures 接口");
  assert.ok(liveApp.includes("storageFailedFromLatest"), "读回应经 storageFailedFromLatest 映射后存入 ctx");
  assert.ok(liveApp.includes("ctx.storageFailed = null"), "进页时应先清空上次结果，避免换空间后沿用旧记录");
});
