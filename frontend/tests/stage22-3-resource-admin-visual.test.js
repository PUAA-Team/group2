// Stage 22-3 资源监控与管理端视觉重做：设备表改卡片（利用率与显存/内存
// 用量条，未上报不冒充 0）、统计面板资源汇总改四列统计条、用户表用户与账号
// 合并为一列、窄屏工具栏与筛选控件改为纵向排布。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { renderCompute } from "../live/compute.js";
import { renderManagement } from "../live/administration.js";
import { renderUsers } from "../live/pages/admin.js";

const node = { id: "nod_1", name: "GPU 开发机", workspace_id: "wsp_1", status: "在线", slots: 2,
  inventory: { hostname: "host", platform: "Windows", cpu_count: 8, memory_mb: 16000, runtime: { cuda_available: true, torch_version: "2.5" } },
  devices: [
    { id: "dev_gpu", name: "RTX 4060", kind: "cuda", hardware_id: "GPU-1111", purpose: "training", present: true, memory_mb: 8188, metrics: { utilization: 45, used_memory_mb: 4094 }, status: "占用", reserved_execution_id: "exe_1" },
    { id: "dev_cpu", name: "CPU", kind: "cpu", hardware_id: "CPU-2222", purpose: "shared", present: true, memory_mb: 16000, metrics: { utilization: null, used_memory_mb: null }, status: "空闲" },
  ] };
const computeCtx = { path: "/admin/resources", params: new URLSearchParams(), q: "", workspace: { id: "wsp_1" }, workspaces: [{ id: "wsp_1", name: "研发" }],
  session: { user: { is_admin: true }, access: { actions: ["resources.read", "resources.manage"] } }, access: { actions: ["resources.read", "resources.manage"] },
  data: { data: [node], runtime: { local_enabled: true, runtimes: [{ id: "llm", configured: true, name: "Qwen" }] } } };

test("资源监控设备页：设备以卡片呈现，利用率与显存用量有进度条", () => {
  const html = renderCompute(computeCtx);
  assert.ok(html.includes('class="device-cards"') && html.includes('class="device-card"'), "设备应渲染为卡片网格");
  assert.ok(html.includes("RTX 4060") && html.includes("8188 MiB") && html.includes("CUDA 就绪"));
  assert.ok(html.includes("45%") && html.includes('data-progress="45"'), "利用率应有数值与进度条");
  assert.ok(html.includes("4094 / 8188 MiB") && html.includes('data-progress="50"'), "显存用量应有数值与进度条");
  assert.ok(html.includes("已预留执行") && html.includes("GPU-1111"), "预留标记与硬件标识应保留");
  assert.ok(!html.includes("显存 / 内存"), "设备表头不应再出现");
  assert.ok(!html.includes(">0%</strong>") && !html.includes('data-progress="0"'), "未上报利用率的 CPU 不应冒充 0%");
  assert.ok(!html.includes("undefined") && !html.includes("NaN"));
});

test("节点详情：设备清单为卡片，含配置策略操作与历史筛选控件", () => {
  const html = renderCompute({ ...computeCtx, data: { ...computeCtx.data, detail: node, history: null } });
  assert.ok(html.includes('class="device-cards"') && html.includes("RTX 4060"));
  assert.ok(html.includes("配置策略"), "管理员在节点详情卡片上应能配置设备策略");
  assert.ok(html.includes("执行核查"), "已预留执行的设备应有核查入口");
  assert.ok(html.includes("console-history-filters") && html.includes("监控时段"), "历史筛选控件应保留");
  assert.ok(html.includes("暂无历史采样"));
  assert.ok(!html.includes("undefined") && !html.includes("NaN"));
});

test("统计面板：资源汇总为四列统计条，失败阶段仍保留", () => {
  const ctx = { path: "/admin/stats", params: new URLSearchParams(), page: 1, q: "", workspace: { id: "w1", name: "空间甲" },
    workspaces: [{ id: "w1", name: "空间甲" }], groups: [], session: { user: { id: "u1", display_name: "成员", account: "member" } },
    access: { actions: [] },
    data: { counts: { users: 1, datasets: 0, models: 0, jobs: 1, active: 1, failed: 0 }, trend: [], states: { running: 1 },
      resources: { storage_bytes: 0, gpu_reserved_seconds: 3600, confirmed_assistant_requests: 2, reported_assistant_tokens: 1200 },
      failure_stages: { training: 2 }, workspaces: [{ id: "w1", name: "空间甲", jobs: 1 }] } };
  const html = renderManagement(ctx);
  assert.ok(html.includes("console-summary-four"), "资源汇总应为四列统计条");
  assert.ok(html.includes("文件存储") && html.includes("0.00 MiB"));
  assert.ok(html.includes("GPU 预留时长") && html.includes("1.000 小时"));
  assert.ok(html.includes("已确认智能请求") && html.includes("已报告 Token"));
  assert.ok(html.includes("失败阶段") && html.includes("训练"), "失败阶段明细应保留");
  assert.ok(!html.includes("undefined") && !html.includes("NaN"));
});

test("用户管理：用户与账号合并为一列，操作按钮齐全", () => {
  const ctx = { workspace: { id: "wsp_1", name: "研发组" }, workspaces: [{ id: "wsp_1", name: "研发组" }],
    session: { user: { id: "usr_1", display_name: "管理", is_admin: true }, access: { actions: ["workspaces.create"] } },
    groups: [], q: "", access: { actions: ["members.manage"], quota: {}, role: "admin" }, params: new URLSearchParams(),
    data: { data: [{ id: "u2", account: "member", display_name: "成员", is_admin: false, group_id: null, active: true }] } };
  const html = renderUsers(ctx);
  assert.ok(html.includes('<strong>成员</strong><span class="secondary">member</span>'), "姓名与账号应在同一单元格两行显示");
  assert.ok(!html.includes("<th>账号</th>"), "账号不应再独占一列");
  for (const action of ["配置", "有效权限", "重置密码", "生成重置码", "停用"]) assert.ok(html.includes(action), `操作按钮应保留：${action}`);
  assert.ok(!html.includes("undefined") && !html.includes("NaN"));
});

test("22-3 样式：设备卡片、四列统计条与窄屏工具栏规则齐全", () => {
  const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "live", "console.css"), "utf8");
  for (const rule of [".device-cards", ".device-card-head", ".device-card-meter", ".console-summary-four",
    ".toolbar .heading-actions .filter-select", ".console-history-filters .select"]) {
    assert.ok(css.includes(rule), `console.css 应包含 ${rule}`);
  }
  assert.ok(css.includes("@media(max-width:767px)"), "应有窄屏断点规则");
});
