// Stage 58-2 总览页大改（58 方向，56-2 版二次重做）：仪表盘式布局——
// 指标区改为 hero 带（首项 40px 大数字主指标 + 次指标竖线分隔），内容
// 分区不再通栏卡片流（主栏最近训练状态点列表 + 侧栏节点健康/快捷入口/
// 近期操作三张卡片），节点健康与最近训练版式各异；待处理事项改走细长
// 提示条；数据口径与 56-2 一致（counts.jobs/failed、nodes 摘要、
// recent_jobs、activity、pending_items），不改后端接口；侧边栏不动。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { renderHome } from "../live/pages/overview.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const tokensCss = readFileSync(join(root, "live", "ui", "tokens.css"), "utf8");
const consoleCss = readFileSync(join(root, "live", "console.css"), "utf8");

const workspace = { id: "wsp_1", name: "研发组", owner_id: "usr_1" };
const session = { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true }, access: { actions: ["workspaces.create"] } };
const base = { workspace, workspaces: [workspace], session, params: new URLSearchParams(), page: 1, q: "", groups: [],
  access: { actions: ["models.read", "models.write", "datasets.write", "members.manage", "training.read", "training.write", "services.write", "assistants.use", "resources.manage"], quota: {}, role: "admin" },
  data: {}, templates: [] };
const nodes = { nodes: { total: 3, online: 2 }, cpu: { total: 2, occupied: 1, disconnected_occupied: 0 }, cuda: { total: 1, occupied: 0, disconnected_occupied: 0 } };
const full = { ...base, data: { counts: { projects: 1, jobs: 5, active: 2, queued: 1, succeeded: 2, failed: 1, datasets: 4, models: 3 },
  nodes, recent_jobs: [], activity: [], pending_items: [] } };

test("hero 带：主次分层、主指标 40px、次指标竖线分隔、仅一项时无次指标区", () => {
  const html = renderHome(full);
  assert.ok(html.includes('<section class="ds-dash-hero">'), "指标区应为 hero 带");
  assert.ok(html.includes('<a href="#/runs" class="ds-dash-hero-main">'), "首项应为主指标链接");
  assert.ok(html.includes('<div class="ds-dash-hero-rest">'), "其余指标应在次指标区");
  assert.ok(tokensCss.includes(".ds-dash-hero-main strong{font-size:40px"), "主指标数字应为 40px");
  assert.ok(tokensCss.includes(".ds-dash-hero-item strong{font-size:var(--text-stat)"), "次指标数字应为统计字号 24px");
  assert.ok(tokensCss.includes(".ds-dash-hero-item{") && tokensCss.includes("border-left:1px solid var(--line)"), "次指标之间应以竖线分隔");
  const single = renderHome({ ...base, data: { counts: { active: 2 }, recent_jobs: [], activity: [], pending_items: [] } });
  assert.ok(single.includes("ds-dash-hero-main") && !single.includes("ds-dash-hero-rest"), "仅一项指标时不应出现次指标区");
  assert.ok(single.includes('href="#/runs?status=running" class="ds-dash-hero-main is-active"'), "仅一项且大于 0 时主指标本身应高亮");
});

test("仪表盘网格：宽屏主栏 : 侧栏 1.6 : 1，中屏及以下单列；主栏无框、侧栏三张卡片", () => {
  const html = renderHome(full);
  assert.ok(tokensCss.includes(".ds-dash-grid{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(300px,1fr)"), "宽屏应为 1.6 : 1 两栏");
  assert.ok(tokensCss.includes("@media(max-width:1279px){.ds-dash-grid{grid-template-columns:1fr}}"), "中屏及以下应单列");
  assert.ok(html.includes('<div class="ds-dash-main">') && html.indexOf("ds-dash-main") < html.indexOf("ds-dash-rail"), "主栏应在侧栏之前");
  assert.ok(!html.includes("ds-section-card"), "总览页不再用 sectionCard");
  assert.equal(html.split('<section class="card ds-dash-rail-section">').length - 1, 3, "侧栏应为三张卡片");
  assert.ok(html.includes('<section class="ds-dash-recent">') && !html.includes('<section class="card ds-dash-recent">'), "主栏最近训练应无框");
});

test("最近训练列表：状态点按状态着色、元数据行齐全、右侧准确率 + 状态", () => {
  const html = renderHome({ ...full, data: { ...full.data,
    recent_jobs: [
      { id: "j1", name: "已完成任务", task_type: "text_classification", status: "succeeded", result: { accuracy: 0.9 }, model_name: "模型A", dataset_name: "数据A", created_at: "2026-11-30T00:00:00Z", started_at: "2026-11-30T00:00:00Z", finished_at: "2026-11-30T01:00:00Z" },
      { id: "j2", name: "进行中任务", task_type: "image_classification", status: "running", result: {}, model_name: "模型B", dataset_name: null, created_at: "2026-11-30T00:00:00Z", started_at: "2026-11-30T00:00:00Z" },
      { id: "j3", name: "失败任务", task_type: "text_classification", status: "failed", result: {}, model_name: "模型A", dataset_name: "数据A", created_at: "2026-11-30T00:00:00Z" },
    ] } });
  assert.ok(html.includes('<ul class="ds-dash-jobs">') && !html.includes("<table"), "最近训练应为列表、不再是表格");
  assert.ok(html.includes('<li class="ds-dash-job is-ok">') && html.includes('<li class="ds-dash-job is-running">') && html.includes('<li class="ds-dash-job is-bad">'), "三行应按状态打点着色");
  assert.ok(html.includes("文本分类 · 模型A · 数据A · 1小时0分 ·"), "已完成行元数据行应含类型/模型/数据集/耗时");
  assert.ok(html.includes("进行中 "), "运行中行应显示进行中耗时");
  assert.ok(html.includes("<strong>90.0%</strong><span>已完成</span>"), "右侧应为准确率 + 状态");
  assert.ok(html.includes("<strong>—</strong><span>运行中</span>"), "无准确率时右侧应显示横线 + 状态");
  assert.ok(tokensCss.includes(".ds-dash-job.is-running .ds-dash-job-dot{background:var(--accent)}"), "运行中状态点应为主色");
  assert.ok(tokensCss.includes(".ds-dash-job.is-ok .ds-dash-job-dot{background:var(--green)}"), "已完成状态点应为绿色");
  assert.ok(tokensCss.includes(".ds-dash-job.is-bad .ds-dash-job-dot{background:var(--red)}"), "失败状态点应为红色");
});

test("节点健康侧栏：紧凑行 + 占用比进度条全宽；待处理细条与近期操作时间线", () => {
  const html = renderHome({ ...full, data: { ...full.data,
    pending_items: [{ label: "待审批加入申请", count: 2, href: "/space" }, { label: "进行中标注批次", count: 1, href: "/annotation" }],
    activity: [{ action: "jobs.create", actor_name: "管理", created_at: "2026-11-30T00:00:00Z" }] } });
  assert.ok(html.includes('<div class="ds-dash-pending"><span class="ds-dash-pending-label">待处理事项</span>'), "待处理应为细长提示条");
  assert.ok(html.includes('<a href="#/space">待审批加入申请 <strong>2</strong></a>'), "待处理项应为 inline 链接 + 数量");
  assert.ok(html.includes('<ul class="ds-dash-timeline">'), "近期操作应为时间线列表");
  assert.ok(html.includes("<strong>创建任务</strong><span>管理</span><time>"), "时间线行应含动作、操作人与时间");
  assert.ok(tokensCss.includes(".ds-dash-node-row .live-progress{display:block;width:100%"), "节点行进度条应全宽");
  assert.ok(!tokensCss.includes("console-activity") && !consoleCss.includes("console-activity"), "旧近期操作行样式不应再出现");
});

test("三档宽度：窄屏 hero 纵向堆叠、主指标 32px、元数据行最多两行截断", () => {
  assert.ok(tokensCss.includes("@media(max-width:767px){\n.ds-dash-hero{flex-direction:column}"), "窄屏 hero 应纵向堆叠");
  assert.ok(tokensCss.includes(".ds-dash-hero-main strong{font-size:32px}"), "窄屏主指标应缩小到 32px");
  assert.ok(tokensCss.includes(".ds-dash-hero-item{border-left:0;border-top:1px solid var(--line)"), "窄屏次指标应改走上边框分隔");
  // 58-7：窄屏元数据行不再无限换行，改为最多两行截断（仍允许换行、不占三行）。
  assert.ok(tokensCss.includes(".ds-dash-job-meta{white-space:normal;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}"), "窄屏元数据行应两行截断");
});

test("新旧对比：58-2 版式与 56-2 版有肉眼可见的结构差别", () => {
  const html = renderHome({ ...full, data: { ...full.data,
    recent_jobs: [{ id: "j1", name: "任务", task_type: "text_classification", status: "succeeded", result: { accuracy: 0.9 }, model_name: "模型A", dataset_name: "数据A", created_at: "2026-11-30T00:00:00Z", started_at: "2026-11-30T00:00:00Z", finished_at: "2026-11-30T01:00:00Z" }],
    activity: [{ action: "jobs.create", actor_name: "管理", created_at: "2026-11-30T00:00:00Z" }],
    pending_items: [{ label: "待审批加入申请", count: 2, href: "/space" }] } });
  // 56-2：统计卡片行 + 四张通栏 sectionCard + 底部双栏网格；
  // 58-2：hero 带 + 主栏/侧栏两栏 + 主栏无框列表 + 侧栏三张卡片。
  for (const old of ["ds-stat-strip", "ds-section-card", "ds-home-bottom", "ds-quick-grid", "ds-quick-tile", "ds-node-health", "console-activity"]) {
    assert.ok(!html.includes(old), `56-2 旧结构 ${old} 应已撤下`);
  }
  for (const fresh of ["ds-dash-hero", "ds-dash-grid", "ds-dash-main", "ds-dash-rail", "ds-dash-jobs", "ds-dash-pending", "ds-dash-timeline"]) {
    assert.ok(html.includes(fresh), `58-2 新结构 ${fresh} 应出现`);
  }
});
