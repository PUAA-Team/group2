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

test("管理员页面区分配置和运行时限制，允许设置三万以上样本", () => {
  const data = { settings: { ...config, max_samples: 40000, password_reset_code_minutes: null,
    worker_credential_days: 45, effective: { max_samples: 40000, sample_ceiling: 50000,
      max_upload_bytes: 8 * 1048576, archive_entry_ceiling: 10020, password_reset_code_minutes: 17 } }, connections: [] };
  const ctx = { path: "/admin/settings", data, groups: [] };
  const html = renderManagement(ctx);
  assert.match(html, /实际生效：样本数/);
  assert.match(html, /40,000/);
  assert.match(html, /8 MiB/);
  assert.match(html, /10,020/);
  assert.match(html, /17 分钟（部署默认）/);
  const { fields } = administrationDialog({ kind: "settings-edit" }, ctx);
  assert.match(fields, /name="max_samples"[^>]*value="40000"[^>]*max="50000"/);
  assert.match(fields, /name="worker_credential_days"[^>]*value="45"/);
});
