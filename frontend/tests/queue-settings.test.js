import test from "node:test";
import assert from "node:assert/strict";
import { administrationDialog, renderManagement } from "../live/administration.js";

const config = {
  platform_name: "研发中心", invitations_enabled: true, self_registration_enabled: false,
  global_concurrent_jobs: 16, max_upload_mib: 10, max_samples: 10000,
  max_queued_jobs: 10000, user_submit_limit_per_minute: 60, inference_reserved_jobs: 2,
};

test("平台设置展示并编辑排队上限与单用户提交频率", () => {
  const html = renderManagement({
    path: "/admin/settings", data: { settings: config, connections: [] }, groups: [],
  });
  assert.ok(html.includes("平台排队上限") && html.includes("10000"));
  assert.ok(html.includes("单用户每分钟提交上限") && html.includes("60"));
  assert.ok(html.includes("推理预留并发") && html.includes("2"));
  const dialog = administrationDialog({ kind: "settings-edit" }, { data: { settings: config }, groups: [] });
  assert.match(dialog.fields, /name="max_queued_jobs"/);
  assert.match(dialog.fields, /name="user_submit_limit_per_minute"/);
  assert.match(dialog.fields, /name="max_queued_jobs"[^>]*value="10000"/);
  assert.match(dialog.fields, /name="user_submit_limit_per_minute"[^>]*value="60"/);
  assert.match(dialog.fields, /name="inference_reserved_jobs"[^>]*value="2"/);
});
