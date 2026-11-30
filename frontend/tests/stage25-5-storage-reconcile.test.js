// Stage 25-5 存储对账管理页面（24-1 残留）：管理端新增 /admin/storage
// 页，调用已有 POST /storage/reconcile 接口，进页即 dry_run 预览孤儿
// 文件（统计条 + 孤儿表 + 缺失记账 + 跳过暂存说明），确认清理走二次
// 确认弹窗（必填勾选），确认后才调 dry_run=false。
import test from "node:test";
import assert from "node:assert/strict";
import { renderStorageReconcile } from "../live/pages/admin.js";
import { administrationAction, administrationDialog, saveAdministration } from "../live/administration.js";
import { renderDialog } from "../live/dialogs.js";

const workspaces = [
  { id: "ws_1", name: "研发空间" },
  { id: "ws_2", name: "测试空间" },
];
const reconcile = {
  workspace_id: "ws_1",
  orphans: [
    { storage_key: "ws_1/datasets/abc123.bin", size_bytes: 2048 },
    { storage_key: "ws_1/models/orphan.safetensors", size_bytes: 1048576 },
  ],
  missing: ["ws_1/datasets/gone.csv"],
  skipped: [{ storage_key: "ws_1/uploads/tmp.upload", reason: "进行中的上传暂存文件" }],
  orphan_count: 2, missing_count: 1, orphan_size_bytes: 1050624, dry_run: true,
};
const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              params: new URLSearchParams(), q: "", workspaces, workspace: workspaces[0],
              storageReconcile: reconcile, data: {} };

test("对账页有工作空间下拉、统计条与孤儿表，文件与大小正确展示", () => {
  const html = renderStorageReconcile(ctx);
  assert.ok(html.includes('data-query-filter="workspace"'), "缺工作空间下拉");
  assert.ok(html.includes("研发空间") && html.includes("测试空间"));
  assert.ok(html.includes('<option value="ws_1" selected'), "当前空间未回显选中");
  assert.ok(html.includes("孤儿文件") && html.includes("孤儿占用空间"));
  assert.ok(html.includes("2.0 KiB") && html.includes("1.00 MiB"), "孤儿文件大小未按 formatSize 展示");
  assert.ok(html.includes("ws_1/datasets/abc123.bin"));
  assert.ok(html.includes("缺失记账") && html.includes("ws_1/datasets/gone.csv"), "缺失记账未展示");
  assert.ok(html.includes("跳过暂存文件") && html.includes("进行中的上传暂存文件 1 个"), "跳过暂存说明缺失");
  assert.ok(html.includes('data-action="admin-reconcile-storage"'), "有孤儿文件时应有确认清理按钮");
});

test("对账页无孤儿文件时无清理按钮、无空间时提示暂无工作空间", () => {
  const clean = { ...reconcile, orphans: [], orphan_count: 0, orphan_size_bytes: 0, missing: [], missing_count: 0, skipped: [] };
  const html = renderStorageReconcile({ ...ctx, storageReconcile: clean });
  assert.ok(html.includes("暂无孤儿文件"));
  assert.ok(!html.includes('data-action="admin-reconcile-storage"'), "无孤儿文件时不应出现清理按钮");
  assert.ok(!html.includes("缺失记账（仅报告"), "无缺失记账时不应出现该分区");
  assert.ok(renderStorageReconcile({ ...ctx, workspaces: [], workspace: null, storageReconcile: null }).includes("暂无工作空间"));
});

test("孤儿文件超过一页时按后端分页展示当前页并给出翻页（stage 28-4）", () => {
  const page = Array.from({ length: 100 }, (_, i) => ({ storage_key: `ws_1/orphan-${i}.bin`, size_bytes: 10 }));
  const html = renderStorageReconcile({ ...ctx, page: 1, storageReconcile: { ...reconcile, orphans: page, orphan_count: 150, orphan_offset: 0, orphan_limit: 100 } });
  assert.ok(html.includes("共 150 个") && html.includes("1 / 2"), "超量时应显示总数与当前页/总页数");
  assert.ok(html.includes("ws_1/orphan-99.bin"));
  assert.ok(!html.includes("仅显示前 100 个孤儿文件"), "分页后不再截断提示");
  const page2 = Array.from({ length: 50 }, (_, i) => ({ storage_key: `ws_1/orphan-${100 + i}.bin`, size_bytes: 10 }));
  const html2 = renderStorageReconcile({ ...ctx, page: 2, storageReconcile: { ...reconcile, orphans: page2, orphan_count: 150, orphan_offset: 100, orphan_limit: 100 } });
  assert.ok(html2.includes("2 / 2"));
  assert.ok(html2.includes("ws_1/orphan-100.bin") && html2.includes("ws_1/orphan-149.bin"));
  assert.ok(!html2.includes("ws_1/orphan-99.bin"));
});

test("确认清理先弹二次确认：弹窗含空间与孤儿数、必填勾选，确认后才调清理接口", async () => {
  const dialog = administrationDialog({ kind: "storage-reconcile-confirm", item: { workspace_id: "ws_1", workspace_name: "研发空间", orphan_count: 2, orphan_size_bytes: 1050624, missing_count: 1 } }, ctx);
  assert.equal(dialog.title, "确认清理孤儿文件");
  assert.equal(dialog.submit, "确认清理");
  assert.ok(dialog.fields.includes("研发空间") && dialog.fields.includes("2 个"));
  assert.ok(dialog.fields.includes("1.00 MiB") && dialog.fields.includes("1 条（仅报告）"));
  assert.ok(dialog.fields.includes("不可恢复"));
  assert.ok(dialog.fields.includes('name="confirm_reconcile" required'));
  const rendered = renderDialog({ kind: "storage-reconcile-confirm", item: { workspace_id: "ws_1", workspace_name: "研发空间", orphan_count: 2, orphan_size_bytes: 1050624, missing_count: 1 } }, ctx);
  assert.ok(rendered.includes('role="dialog"') && rendered.includes("确认清理"));

  let opened = null;
  const helpers = { api: {}, ctx: { ...ctx }, openModal(kind, item) { opened = [kind, item]; }, render() {}, load() {}, toast() {} };
  assert.equal(await administrationAction("admin-reconcile-storage", "ws_1", helpers), true);
  assert.equal(opened[0], "storage-reconcile-confirm");
  assert.equal(opened[1].workspace_id, "ws_1");
  assert.equal(opened[1].workspace_name, "研发空间");
  assert.equal(opened[1].orphan_count, 2);

  const calls = [];
  const api = { async request(path, opts) { calls.push([path, opts?.method, opts?.body]); return { data: { deleted_count: 2, failed: [] } }; } };
  const item = { workspace_id: "ws_1" };
  const unchecked = new FormData();
  await assert.rejects(saveAdministration(api, { kind: "storage-reconcile-confirm", item }, unchecked, ctx), /请先勾选确认清理孤儿文件/);
  assert.equal(calls.length, 0, "未勾选确认时不应发清理请求");
  const checked = new FormData(); checked.set("confirm_reconcile", "on");
  const result = await saveAdministration(api, { kind: "storage-reconcile-confirm", item }, checked, ctx);
  assert.deepEqual(calls, [["/admin/workspaces/ws_1/storage/reconcile", "POST", { dry_run: false, limit: 100 }]]);
  assert.equal(result.toast, "已清理 2 个孤儿文件");
});

test("清理有单个文件失败时提示如实报失败数", async () => {
  const api = { async request() { return { data: { deleted_count: 1, failed: [{ storage_key: "ws_1/bad.bin", reason: "权限不足" }] } }; } };
  const checked = new FormData(); checked.set("confirm_reconcile", "on");
  const result = await saveAdministration(api, { kind: "storage-reconcile-confirm", item: { workspace_id: "ws_1" } }, checked, ctx);
  assert.equal(result.toast, "已清理 1 个孤儿文件，1 个失败（原因见下方）");
});
