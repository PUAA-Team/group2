import test from "node:test";
import assert from "node:assert/strict";
import { renderAssetDetail } from "../live/pages/assets.js";
import { renderDialog } from "../live/dialogs.js";
import { dataAction, saveDataWorkflow } from "../live/data-actions.js";

test("OBS 仅在已配置环境展示，确认后才备份选中版本", async () => {
  const version = { id: "v2", number: 2, filename: "test.csv", format: "csv", size_bytes: 20, status: "available" };
  const ctx = { workspace: { id: "ws" }, access: { actions: ["datasets.write"] },
    data: { item: { id: "ds", name: "样例", task_type: "text_classification" }, versions: { data: [version] } } };
  const render = () => renderAssetDetail("datasets", ctx);
  assert.doesNotMatch(render(), /data-obs-backup|云端副本/);
  version.obs_enabled = true;
  assert.match(render(), /data-action="data-obs-backup" data-id="v2"/);
  let modal;
  const calls = [];
  const api = { request: (...args) => calls.push(args) };
  await dataAction("data-obs-backup", "v2", { ctx, api, openModal(kind, item) { modal = { kind, item, workspaceId: "ws" }; } });
  assert.match(renderDialog(modal, ctx), /云端副本仍保留/);
  assert.deepEqual(calls, []);
  await saveDataWorkflow(api, modal, null, ctx);
  assert.deepEqual(calls, [["/workspaces/ws/datasets/ds/versions/v2/obs-backup", { method: "POST" }]]);
  version.obs_verified_at = "2026-12-24T00:00:00Z";
  assert.match(render(), /重新备份/);
  ctx.access.actions = ["datasets.read"];
  assert.match(render(), /下载云端副本/);
  assert.doesNotMatch(render(), /data-obs-backup/);
});
