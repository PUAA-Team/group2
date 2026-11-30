// Stage 27-5 个人会话弹窗客户端双字段展示（26-1 残留）：个人会话退出
// 确认弹窗不再用“客户端”单字段（有 IP 时不展示 User-Agent），改为
// “客户端 IP”与“客户端标识”两行展示，与管理端会话页客户端列一致；
// 缺失字段显示“—”。
import test from "node:test";
import assert from "node:assert/strict";
import { administrationDialog } from "../live/administration.js";

const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              data: { data: [], pagination: { page: 1, page_size: 20, total: 0 } } };
const base = { id: "ses_2", user_id: "usr_2", user_account: "member",
               user_display_name: "成员", created_at: "2026-11-27T08:10:00Z",
               last_active_at: "2026-11-27T08:20:00Z", expires_at: "2026-11-28T08:10:00Z" };

test("退出该设备弹窗同时展示客户端 IP 与 User-Agent 两行", () => {
  const dialog = administrationDialog(
    { kind: "session-revoke-own-confirm",
      item: { ...base, client_ip: "10.0.0.2", client_agent: "Mozilla/5.0 (Windows) Firefox/144.0" } }, ctx);
  assert.equal(dialog.title, "退出该设备");
  assert.ok(dialog.fields.includes("客户端 IP"), "应有客户端 IP 一行");
  assert.ok(dialog.fields.includes("客户端标识"), "应有客户端标识一行");
  assert.ok(dialog.fields.includes("10.0.0.2"), "应展示客户端 IP");
  assert.ok(dialog.fields.includes("Mozilla/5.0 (Windows) Firefox/144.0"), "有 IP 时也应展示 User-Agent");
  assert.ok(!dialog.fields.includes("<dt>客户端</dt>"), "不应再有合并的客户端单字段");
});

test("缺失的客户端字段显示“—”，另一字段仍正常展示", () => {
  const onlyIp = administrationDialog(
    { kind: "session-revoke-own-confirm", item: { ...base, client_ip: "10.0.0.2" } }, ctx);
  assert.ok(onlyIp.fields.includes("10.0.0.2"));
  assert.ok(onlyIp.fields.includes("<dt>客户端标识</dt><dd>—</dd>"), "缺失 User-Agent 时该行应显示“—”");
  const onlyAgent = administrationDialog(
    { kind: "session-revoke-own-confirm", item: { ...base, client_agent: "curl/8.0" } }, ctx);
  assert.ok(onlyAgent.fields.includes("<dt>客户端 IP</dt><dd>—</dd>"), "缺失 IP 时该行应显示“—”");
  assert.ok(onlyAgent.fields.includes("curl/8.0"));
  const neither = administrationDialog({ kind: "session-revoke-own-confirm", item: base }, ctx);
  assert.ok(neither.fields.includes("<dt>客户端 IP</dt><dd>—</dd>"));
  assert.ok(neither.fields.includes("<dt>客户端标识</dt><dd>—</dd>"));
});

test("客户端字段转义，不输出未转义标记", () => {
  const dialog = administrationDialog(
    { kind: "session-revoke-own-confirm",
      item: { ...base, client_ip: "1.2.3.4", client_agent: "<script>alert(1)</script>" } }, ctx);
  assert.ok(!dialog.fields.includes("<script>alert(1)</script>"), "User-Agent 不得原样输出标记");
  assert.ok(dialog.fields.includes("&lt;script&gt;"));
});
