// Stage 58-7 视觉回归与三档宽度走查：断点统一、375px 作业行两行截断、
// 会话管理页与存储对账页改行列表、审计 heads/rows 死代码清理、节点
// 详情 slots 缺失显示横线、作业新建/编辑弹窗补 inline 参数提示。
// 每页新旧对比说明见 docs/stage58-7/实施与验收.md。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { renderSessions, renderStorageReconcile } from "../live/pages/admin.js";
import { renderManagement } from "../live/administration.js";
import { renderCompute } from "../live/compute.js";
import { workflowDialog } from "../live/workflows.js";
import { ASSET_VERSION } from "../live/ui/version.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "live");
const stylesRoot = join(dirname(fileURLToPath(import.meta.url)), "..", "styles");
const readCss = name => readFileSync(join(root, name), "utf8");
const readStyleCss = name => readFileSync(join(stylesRoot, name), "utf8");
const readSource = name => readFileSync(join(root, name), "utf8");

test("断点统一：通用窄屏口径为 767px、中屏为 1279px，700px/699px 已清零", () => {
  for (const name of ["console.css", "live.css", "ui/tokens.css"]) {
    const css = readCss(name);
    assert.ok(!css.includes("max-width:700px") && !css.includes("max-width:699px"),
      `${name} 不应再有 700px/699px 断点`);
  }
  const tokens = readCss("ui/tokens.css");
  assert.ok(tokens.includes("@media(max-width:1279px)") && tokens.includes("@media(max-width:767px)"),
    "tokens.css 应有 1279px/767px 两档媒体查询");
  const consoleCss = readCss("console.css");
  assert.ok(consoleCss.includes("@media(max-width:1279px){.console-summary-six{grid-template-columns:repeat(3,minmax(0,1fr))"),
    "六列统计条中屏应为三列（1279px）");
  assert.ok(consoleCss.includes("@media(max-width:767px){.console-summary-six{grid-template-columns:repeat(2,minmax(0,1fr))"),
    "六列统计条窄屏应为两列（767px）");
  assert.ok(consoleCss.includes(".console-summary-three{grid-template-columns:repeat(2,minmax(0,1fr))"),
    "三列统计条窄屏仍为两列");
});

test("断点统一：组件级例外保留原值并有注释说明", () => {
  const liveCss = readCss("live.css");
  assert.ok(liveCss.includes("@media(max-width:1000px)"), "顶栏 1000px 例外应保留");
  assert.ok(liveCss.includes("@media(max-width:600px)"), "顶栏 600px 例外应保留");
  assert.ok(liveCss.includes("@media(max-width:1050px)"), "执行图表 1050px 例外应保留");
  const consoleCss = readCss("console.css");
  assert.ok(consoleCss.includes("@media(max-width:620px)"), "标注工作台 620px 例外应保留");
  assert.ok(readCss("ui/tokens.css").includes("组件级例外保留原值"),
    "tokens.css 头注释应说明组件级例外");
});

test("断点统一：共享 styles/ 的 699px 窄屏口径同样统一为 767px", () => {
  for (const name of ["layout.css", "pages.css"]) {
    const css = readStyleCss(name);
    assert.ok(!css.includes("max-width:699px"), `${name} 不应再有 699px 断点`);
    assert.ok(css.includes("@media(max-width:767px)"), `${name} 窄屏口径应为 767px`);
  }
  const pages = readStyleCss("pages.css");
  assert.ok(pages.includes("@media(max-width:767px){.modal-layer{padding:0;place-items:stretch}"),
    "弹窗窄屏全屏规则应随口径移到 767px");
  assert.ok(pages.includes("@media(max-width:1023px)"), "总览/向导 1023px 组件例外应保留");
});

test("375px 作业行：窄屏下行元数据最多两行截断，不占三行", () => {
  const tokens = readCss("ui/tokens.css");
  assert.ok(tokens.includes(".ds-job-row-meta{white-space:normal;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}"),
    "作业行元数据窄屏应两行截断");
  assert.ok(tokens.includes(".ds-dash-job-meta{white-space:normal;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}"),
    "总览最近训练元数据窄屏应两行截断");
});

const sessions = [
  { id: "ses_1", user_id: "usr_1", user_account: "owner", user_display_name: "管理员",
    created_at: "2026-11-27T08:00:00Z", last_active_at: "2026-11-27T09:30:00Z",
    expires_at: "2026-11-28T08:00:00Z", client_ip: "127.0.0.1",
    client_agent: "Mozilla/5.0 (Macintosh) Chrome/143.0", current: true },
  { id: "ses_2", user_id: "usr_2", user_account: "member", user_display_name: "成员",
    created_at: "2026-11-27T08:10:00Z", last_active_at: "2026-11-27T08:20:00Z",
    expires_at: "2026-11-28T08:10:00Z", client_ip: "10.0.0.2",
    client_agent: "Mozilla/5.0 (Windows) Firefox/144.0", current: false },
];
const sessionCtx = { session: { user: { id: "usr_1", display_name: "管理员", is_admin: true } },
  params: new URLSearchParams(), q: "",
  data: { data: sessions, pagination: { page: 1, page_size: 20, total: 2 } } };

test("会话管理页：七列表格改为行列表，元数据带标签、当前会话不可踢", () => {
  const html = renderSessions(sessionCtx);
  assert.ok(html.includes('<ul class="ds-admin-rows">'), "会话页应走行列表");
  assert.ok(!html.includes("<table"), "会话页不应再有表格");
  assert.ok(html.includes("登录时间") && html.includes("最后活跃") && html.includes("过期时间") && html.includes("客户端"),
    "元数据行应带四项标签");
  assert.ok(html.includes("127.0.0.1") && html.includes("Chrome/143.0"), "客户端标识应展示");
  assert.ok(html.includes('data-action="admin-revoke-session" data-id="ses_2"'), "他人会话应可踢出");
  assert.ok(!html.includes('data-action="admin-revoke-session" data-id="ses_1"'), "当前会话不应出现踢出按钮");
  assert.ok(html.includes('class="ds-filter-bar"'), "筛选栏应收进白底横条");
  const empty = renderSessions({ ...sessionCtx, data: { data: [], pagination: { page: 1, page_size: 20, total: 0 } } });
  assert.ok(empty.includes("暂无在线会话") && !empty.includes("admin-revoke-session"), "空态口径不变");
});

const reconcile = { workspace_id: "ws_1",
  orphans: [{ storage_key: "ws_1/models/orphan.safetensors", size_bytes: 1048576 }],
  missing: ["ws_1/datasets/lost.bin"], skipped: [],
  orphan_count: 1, missing_count: 1, orphan_size_bytes: 1048576, dry_run: true };
const storageCtx = { workspaces: [{ id: "ws_1", name: "研发空间" }], workspace: { id: "ws_1", name: "研发空间" },
  session: { user: { id: "u1", display_name: "管理", is_admin: true } }, params: new URLSearchParams(), q: "",
  page: 1, storageReconcile: reconcile,
  storageFailed: { workspace_id: "ws_1",
    failed: [{ storage_key: "ws_1/artifacts/bad.bin", error_type: "PermissionError", reason: "拒绝访问" }],
    skipped_failed: [], remaining_orphan_count: 1 } };

test("存储对账页：孤儿/缺失记账/上次清理失败三张表格改为行列表", () => {
  const html = renderStorageReconcile(storageCtx);
  assert.ok(!html.includes("<table"), "对账页不应再有表格");
  assert.ok(html.includes("ds-admin-rows"), "对账页应走行列表");
  assert.ok(html.includes("ws_1/models/orphan.safetensors") && html.includes("1.00 MiB"), "孤儿文件与大小应展示");
  assert.ok(html.includes("ws_1/datasets/lost.bin") && html.includes("缺失记账"), "缺失记账分区应保留");
  assert.ok(html.includes("ws_1/artifacts/bad.bin") && html.includes("PermissionError") && html.includes("拒绝访问"),
    "上次清理失败应带异常类型与原因");
  assert.ok(html.includes('class="ds-admin-row is-bad"'), "失败行应用红色状态点");
  assert.ok(html.includes('data-action="admin-reconcile-storage"'), "有孤儿文件时应有确认清理按钮");
  const clean = renderStorageReconcile({ ...storageCtx,
    storageReconcile: { ...reconcile, orphans: [], orphan_count: 0, orphan_size_bytes: 0, missing: [], missing_count: 0 },
    storageFailed: null });
  assert.ok(clean.includes("暂无孤儿文件") && !clean.includes('data-action="admin-reconcile-storage"'),
    "无孤儿文件时空态与无清理按钮口径不变");
});

test("审计分支：heads/rows 不再为 audit 计算八列表格，时间线行为不变", () => {
  const source = readSource("administration.js");
  assert.ok(!source.includes('kind === "audit" ? ["时间"'), "heads 不应再有 audit 分支");
  assert.ok(!source.includes('if (kind === "audit") return [date(item.created_at)'),
    "rows 不应再为 audit 计算表格行");
  const row = { created_at: "2026-11-27T08:00:00Z", action: "workspaces.create", actor_name: "管理",
    workspace_name: "研发组", target_id: "w1", result: "success", error_code: null, request_id: "req-1" };
  const base = { workspace: { id: "w1", name: "研发组" }, workspaces: [{ id: "w1", name: "研发组" }],
    session: { user: { id: "u1", display_name: "管理", is_admin: true } }, params: new URLSearchParams(),
    page: 1, q: "", access: { actions: [] }, data: {} };
  const pagination = { page: 1, page_size: 20, next_cursor: null, has_more: false };
  const html = renderManagement({ ...base, path: "/admin/audit",
    data: { data: [row], pagination: { ...pagination, has_more: true, next_cursor: "Y3Vyc29y" } } });
  assert.ok(html.includes("ds-audit-timeline") && html.includes("创建空间"), "审计页仍走时间线");
  assert.ok(html.includes("第 1 页") && html.includes("Y3Vyc29y"), "游标翻页器口径不变");
  const jobs = renderManagement({ ...base, path: "/admin/jobs",
    data: { data: [{ id: "job_1", name: "训练 A", kind: "train", workspace_id: "w1", workspace_name: "研发组",
      actor_name: "管理", status: "succeeded", device_kind: "cpu", created_at: "2026-11-27T08:00:00Z" }],
      pagination: { page: 1, page_size: 20, total: 1 } } });
  assert.ok(jobs.includes("训练 A") && jobs.includes("<table"), "作业目录仍走表格");
});

const computeCtx = { path: "/admin/resources", params: new URLSearchParams(), q: "",
  workspace: { id: "wsp_1" }, workspaces: [{ id: "wsp_1", name: "研发" }],
  session: { user: { is_admin: true }, access: { actions: ["resources.read", "resources.manage"] } },
  access: { actions: ["resources.read", "resources.manage"] },
  data: { data: [], runtime: { local_enabled: true, runtimes: [] } } };

test("节点详情：slots 缺失时执行槽位显示横线，不留空", () => {
  const noSlots = { id: "nod_9", name: "新节点", workspace_id: "wsp_1", status: "在线",
    inventory: { hostname: "host9", platform: "Linux", cpu_count: 4, memory_mb: 8000, runtime: {} }, devices: [] };
  const html = renderCompute({ ...computeCtx, data: { ...computeCtx.data, detail: noSlots, history: null } });
  assert.ok(html.includes("执行槽位"), "详情应有执行槽位一项");
  assert.ok(!html.includes("undefined"), "缺失 slots 不应输出 undefined");
  const grid = html.slice(html.indexOf("执行槽位"), html.indexOf("执行槽位") + 120);
  assert.ok(grid.includes("—"), "缺失 slots 应显示横线");
  const withSlots = renderCompute({ ...computeCtx,
    data: { ...computeCtx.data, detail: { ...noSlots, slots: 0 }, history: null } });
  assert.ok(withSlots.includes("执行槽位") && !withSlots.slice(withSlots.indexOf("执行槽位"), withSlots.indexOf("执行槽位") + 120).includes("—"),
    "slots 为 0 是有效值，不应被当成缺失");
});

test("作业新建/编辑弹窗：训练参数输入框带 inline 提示位", () => {
  const dialog = workflowDialog({ kind: "job-new", item: { kind: "train" } },
    { data: { nodes: [], projects: [] } });
  for (const key of ["epochs", "batch_size", "learning_rate", "validation_ratio", "seed", "max_length"])
    assert.ok(dialog.fields.includes(`data-param-range="${key}"`), `应有 ${key} 的实时校验标记`);
  for (const key of ["epochs", "batch_size", "learning_rate", "validation_ratio", "seed", "max_length"])
    assert.ok(dialog.fields.includes(`data-param-hint="${key}"`), `应有 ${key} 的 inline 提示位`);
  const edit = workflowDialog({ kind: "job-edit", item: { kind: "train", config: { epochs: 10 } } },
    { data: { nodes: [], projects: [] } });
  assert.ok(edit.fields.includes('data-param-range="epochs"'), "编辑弹窗同样应有提示位");
});

test("缓存版本：ASSET_VERSION 已 bump 到 stage57-10", () => {
  assert.equal(ASSET_VERSION, "stage57-10");
});
