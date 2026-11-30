// Stage 30-5 会话弹窗客户端标识极窄屏宽度调整（29-2 残留）：弹窗内
// .live-source 默认上限 280px，700px 以下弹窗占满屏宽、信息列只剩约 200px，
// 超长 UA 会把弹窗撑宽；本轮在 700px 以下把弹窗内客户端标识行的省略上限
// 收至 180px，只调弹窗内两处（管理端踢出会话弹窗、个人会话退出确认弹窗），
// 列表页列宽不动。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { administrationDialog } from "../live/administration.js";

const liveCss = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "live", "live.css"), "utf8");
const ctx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
              data: { data: [], pagination: { page: 1, page_size: 20, total: 0 } } };
const adminBase = { id: "ses_2", user_id: "usr_2", user_account: "member",
  user_display_name: "成员", created_at: "2026-11-27T08:10:00Z",
  last_active_at: "2026-11-27T08:20:00Z", expires_at: "2026-11-28T08:10:00Z" };
const ownBase = { id: "ses_1", user_id: "usr_1", created_at: "2026-11-27T08:10:00Z",
  last_active_at: "2026-11-27T08:20:00Z", expires_at: "2026-11-28T08:10:00Z" };
const longUA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36 Edg/144.0.0.0";

test("极窄屏规则存在：700px 以下弹窗内 .live-source 上限 180px", () => {
  assert.ok(liveCss.includes("@media(max-width:700px){.modal-body .live-source{max-width:180px}}"),
    "live.css 应含 700px 以下弹窗内 .live-source 收至 180px 的规则");
});

test("两处弹窗均走新上限：客户端标识行仍用 .live-source 省略写法", () => {
  // 两处弹窗的字段都渲染进 .modal-body，同一条规则同时覆盖两者；这里钉住
  // 两处弹窗的客户端标识行确实是 .live-source 元素（而非换行文本），规则
  // 才对它们生效；IP 行与 29-2 的省略 + 悬停写法不变。
  for (const [kind, item] of [
    ["session-revoke-confirm", { ...adminBase, client_ip: "10.0.0.2", client_agent: longUA }],
    ["session-revoke-own-confirm", { ...ownBase, client_ip: "10.0.0.3", client_agent: longUA }],
  ]) {
    const dialog = administrationDialog({ kind, item }, ctx);
    assert.ok(dialog.fields.includes(`<span class="secondary live-source" title="${longUA}">${longUA}</span>`),
      `${kind}：客户端标识行应仍是 .live-source 省略元素，才受弹窗内 180px 规则约束`);
    assert.ok(dialog.fields.includes("<dt>客户端 IP</dt><dd>10.0.0."), `${kind}：IP 行应保持原样展示`);
  }
});

test("列表页列宽不动：.live-source 默认上限仍为 280px", () => {
  assert.ok(liveCss.includes(".live-source{display:inline-block;max-width:280px;"),
    "live.css 里 .live-source 的默认上限应仍为 280px，只在弹窗内收窄");
  // 700px 规则只应出现一次，且只约束 .modal-body 内，不改其他位置的上限。
  const narrowRules = liveCss.match(/@media\(max-width:700px\)\{[^}]*\.live-source[^}]*\}/g) || [];
  assert.equal(narrowRules.length, 1, "700px 以下的 .live-source 规则应只有弹窗内一条");
  assert.ok(narrowRules[0].startsWith("@media(max-width:700px){.modal-body .live-source"),
    "700px 以下的 .live-source 规则应只作用于 .modal-body 内");
});
