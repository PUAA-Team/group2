// Stage 29-2 会话弹窗超长 UA 省略 + 悬停查看（28-1/27-5 残留）：管理端
// 踢出会话弹窗与个人会话退出确认弹窗的“客户端标识”行，超长 UA 改为省略
// + title 悬停查看全文（与管理端会话页客户端列同一写法），IP 行不变，
// 转义口径不变；短 UA 不省略，缺失仍显示“—”。
import test from "node:test";
import assert from "node:assert/strict";
import { administrationDialog } from "../live/administration.js";

const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              data: { data: [], pagination: { page: 1, page_size: 20, total: 0 } } };
const adminBase = { id: "ses_2", user_id: "usr_2", user_account: "member",
  user_display_name: "成员", created_at: "2026-11-27T08:10:00Z",
  last_active_at: "2026-11-27T08:20:00Z", expires_at: "2026-11-28T08:10:00Z" };
const ownBase = { id: "ses_1", user_id: "usr_1", created_at: "2026-11-27T08:10:00Z",
  last_active_at: "2026-11-27T08:20:00Z", expires_at: "2026-11-28T08:10:00Z" };
const longUA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36 Edg/144.0.0.0";

test("两处弹窗：超长 UA 省略且悬停见全文，IP 行不变", () => {
  for (const [kind, item] of [
    ["session-revoke-confirm", { ...adminBase, client_ip: "10.0.0.2", client_agent: longUA }],
    ["session-revoke-own-confirm", { ...ownBase, client_ip: "10.0.0.3", client_agent: longUA }],
  ]) {
    const dialog = administrationDialog({ kind, item }, ctx);
    assert.ok(dialog.fields.includes(`<span class="secondary live-source" title="${longUA}">${longUA}</span>`),
      `${kind}：超长 UA 应以省略 + title 悬停全文展示`);
    assert.ok(dialog.fields.includes("<dt>客户端 IP</dt><dd>10.0.0."), `${kind}：IP 行应保持原样展示`);
  }
});

test("两处弹窗：短 UA 同样走省略写法，缺失仍显示“—”", () => {
  for (const [kind, item] of [
    ["session-revoke-confirm", { ...adminBase, client_ip: "10.0.0.2", client_agent: "curl/8.0" }],
    ["session-revoke-own-confirm", { ...ownBase, client_ip: "10.0.0.3", client_agent: "curl/8.0" }],
  ]) {
    const dialog = administrationDialog({ kind, item }, ctx);
    assert.ok(dialog.fields.includes(`<span class="secondary live-source" title="curl/8.0">curl/8.0</span>`),
      `${kind}：短 UA 也应带 title 悬停写法`);
  }
  const noAgent = administrationDialog(
    { kind: "session-revoke-confirm", item: { ...adminBase, client_ip: "10.0.0.2" } }, ctx);
  assert.ok(noAgent.fields.includes("<dt>客户端标识</dt><dd>—</dd>"), "缺失 User-Agent 时该行仍显示“—”");
});

test("两处弹窗：含标记的 UA 仍转义输出", () => {
  for (const [kind, item] of [
    ["session-revoke-confirm", { ...adminBase, client_ip: "1.2.3.4", client_agent: "<script>alert(1)</script>" }],
    ["session-revoke-own-confirm", { ...ownBase, client_ip: "1.2.3.4", client_agent: "<img src=x onerror=alert(1)>" }],
  ]) {
    const dialog = administrationDialog({ kind, item }, ctx);
    assert.ok(!dialog.fields.includes("<script>alert(1)</script>"), `${kind}：User-Agent 不得原样输出标记`);
    assert.ok(!dialog.fields.includes("<img src=x"), `${kind}：User-Agent 不得原样输出标记`);
    assert.ok(dialog.fields.includes("&lt;"), `${kind}：标记应被转义`);
    assert.ok(dialog.fields.includes('title="&lt;'), `${kind}：title 属性里的标记也应被转义`);
  }
});
