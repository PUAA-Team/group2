import { ADMIN_NAV, badge, card, escapeHtml as e, icon, NAV_GROUPS, pageHeader } from "./ui/ui.js?v=stage61-1";
export { badge, card, e, icon, pageHeader };
// Stage 56-1 设计基座：共享组件（页面头 / 统计卡片行 / 区块卡片 / 元数据网格）统一经此 re-export，
// 各页面仍从 ../components.js 导入，导入路径不变。
export { dsJobHero, dsMetaGrid, dsNodeCard, dsPageHeader, sectionCard, statStrip } from "./ui/components.js?v=stage61-1";
export const pageTitle = path => [...NAV_GROUPS.flatMap(group => group.children), ...ADMIN_NAV].find(([, href]) => path === href || path.startsWith(`${href}/`))?.[0] || "工作空间";

export const TASKS = { text_classification: "文本分类", image_classification: "图像分类", llm_sft: "指令微调" };
export const ACTIONS = [
  ["workspaces.create", "创建空间"], ["members.manage", "管理成员"], ["models.read", "查看模型"],
  ["models.write", "维护模型"], ["datasets.read", "查看数据"], ["datasets.write", "维护数据"],
  ["audit.read", "查看审计"], ["users.manage", "管理用户"], ["groups.manage", "管理用户组"],
  ["resources.read", "查看资源"], ["resources.manage", "管理资源"],
  ["training.read", "查看训练"], ["training.write", "管理训练"], ["services.read", "查看服务"], ["services.write", "管理服务"], ["services.invoke", "调用服务"],
  ["settings.manage", "管理系统设置"], ["assistants.use", "使用智能辅助"],
];
export const QUOTAS = [["gpu_count", "GPU 数量"], ["concurrent_jobs", "并发任务"], ["storage_gib", "存储 GiB"]];
export const STATUS = { registered: "已登记", available: "可训练", needs_annotation: "待标注" };
export const date = value => value ? new Date(value).toLocaleString("zh-CN", { hour12: false }) : "—";
// 时长（毫秒）转中文：1小时5分 / 3分12秒 / 45秒；非法或负值返回 "—"。
export function durationText(milliseconds) {
  if (milliseconds == null || milliseconds === "") return "—";
  const seconds = Math.floor(Number(milliseconds) / 1000);
  if (!Number.isFinite(seconds) || seconds < 0) return "—";
  if (seconds < 60) return `${seconds}秒`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}分${seconds % 60}秒`;
  return `${Math.floor(minutes / 60)}小时${minutes % 60}分`;
}
// 57-7：停滞提示——后端 job.stall（运行中训练作业才有）；57-9 扩到
// 运行中/准备中的训练与评估作业：stalled 为真时在列表行与详情页给提示；
// 59-3 再扩到正在停止的作业：chip 与横幅文案按状态区分，stopping 时
// 提示“正在停止中已停滞”，处置建议改为检查节点与联系管理员（作业已在
// 停止，不再建议“停止作业并重跑”）。
// idle_seconds 是无进展时长（秒），last_progress_at 是最近一次指标事件
// 时间（无事件时为执行开始时间，再无执行记录时为作业创建时间）。
// 时长只给到分钟/小时，不带秒（与“约”口径一致）。
export function idleText(seconds) {
  const value = Math.floor(Number(seconds) || 0);
  if (value < 60) return `${value}秒`;
  const minutes = Math.floor(value / 60);
  if (minutes < 60) return `${minutes}分钟`;
  const hours = Math.floor(minutes / 60);
  return minutes % 60 ? `${hours}小时${minutes % 60}分钟` : `${hours}小时`;
}
export const stallChip = job => job.stall?.stalled
  ? `<span class="ds-stall" title="最近一次指标进展：${date(job.stall.last_progress_at)}">${job.status === "stopping" ? "停止中已停滞" : "已停滞"}约 ${idleText(job.stall.idle_seconds)}</span>` : "";
// 57-9：横幅文案按 kind 区分（训练/评估）；59-3 再按状态区分：stopping 时
// 提示“正在停止中已停滞”，处置建议改为检查节点与联系管理员。
export const stallBanner = job => job.stall?.stalled
  ? job.status === "stopping"
    ? `<div class="notice notice-warning" role="alert">该${job.kind === "evaluate" ? "评估" : "训练"}正在停止中已停滞约 ${idleText(job.stall.idle_seconds)}，最近一次指标进展在 ${date(job.stall.last_progress_at)}。停止指令可能未送达 Worker，请检查计算节点是否仍在运行；如长时间无法停止，请联系管理员处理。</div>`
    : `<div class="notice notice-warning" role="alert">该${job.kind === "evaluate" ? "评估" : "训练"}已停滞约 ${idleText(job.stall.idle_seconds)}，最近一次指标进展在 ${date(job.stall.last_progress_at)}。Worker 可能已停止上报，请检查计算节点是否仍在运行；确认无进展后可停止作业并重跑。</div>` : "";

// 任务耗时：已结束用 started_at→finished_at；运行中显示“进行中 · 已用 X”；
// 未开始（无 started_at）回落到创建时间仅作“进行中”估算，否则为 "—"。
export function jobDuration(item, now = Date.now()) {
  const start = item.started_at || item.created_at;
  if (!start) return "—";
  const startMs = new Date(start).getTime();
  if (item.finished_at) return durationText(new Date(item.finished_at).getTime() - startMs);
  if (["running", "preparing", "stopping"].includes(item.status)) return `进行中 ${durationText(now - startMs)}`;
  return "—";
}
// 进度条：宽度不写行内 style 属性（CSP style-src 'self' 会拦截行内样式），
// 只输出 data-progress，渲染后由 applyProgressWidths() 经 CSSOM 赋值宽度。
export const progressBar = pct => {
  const value = Number(pct);
  const clamped = Number.isFinite(value) ? Math.max(0, Math.min(100, Math.round(value))) : 0;
  return `<span class="live-progress"><span data-progress="${clamped}"></span></span>`;
};
// 把 [data-progress] 的宽度经 CSSOM 写到元素 style 上；
// 经 JS 设置 style 属性不受 CSP style-src 'unsafe-inline' 限制。
export function applyProgressWidths(root) {
  if (!root?.querySelectorAll) return;
  root.querySelectorAll("[data-progress]").forEach(el => {
    const value = Number(el.dataset?.progress);
    if (Number.isFinite(value)) el.style.width = `${Math.max(0, Math.min(100, value))}%`;
  });
}
// 受信任的 HTML 片段标记：table() 只原样输出 raw() 包裹的内容，其余单元格一律转义。
export function raw(html) { return { __rawHtml: true, html: String(html) }; }
const cellHtml = cell => cell && typeof cell === "object" && cell.__rawHtml ? cell.html : e(cell ?? "");
export const btn = (text, action, value = "", kind = "secondary", disabled = false) => `<button type="button" class="btn btn-${kind}" data-action="${e(action)}" data-id="${e(value)}" ${disabled ? "disabled" : ""}>${e(text)}</button>`;
export const tag = text => `<span class="chip">${e(text)}</span>`;
export const link = (name, href) => `<a class="row-link" href="#${e(href)}">${e(name)}</a>`;
export const options = (items, selected = "") => items.map(([value, label]) => `<option value="${e(value)}" ${String(selected) === String(value) ? "selected" : ""}>${e(label)}</option>`).join("");
// 客户端标识省略 + 悬停查看（stage 29-2，28-1/27-5 残留）：与管理端会话页
// 客户端列同一写法（.live-source 省略 + title 悬停全文）；缺失时显示“—”，
// 内容经 e() 转义。会话弹窗与会话列表共用这一写法。
export const clientAgent = agent => agent ? `<span class="secondary live-source" title="${e(agent)}">${e(agent)}</span>` : "—";
// 邀请列表宽限期解析（stage 29-1，30-2 抽出共用）：接口返回优先，
// 未返回有效值时回落到 URL 参数，仍无有效值时返回 null（默认 7 天）。
const resolveGraceDays = (graceDays, fallback = "") => {
  const fromApi = Number.isInteger(graceDays) && graceDays >= 0 && graceDays <= 365 ? graceDays : null;
  const fromUrl = /^\d+$/.test(fallback) && Number(fallback) <= 365 ? Number(fallback) : null;
  return fromApi ?? fromUrl;
};
// 邀请列表宽限期选择器回显（stage 29-1，28-2 残留；30-2 改为自定义值
// 选中“自定义天数”）：以后端接口返回的 grace_days 为准（7 天对应默认空
// 选项，0/30 对应预设值）；接口未返回有效值时回落到 URL 参数，仍无有效值
// 时选中默认。非预设有效值（如 14 天）选中“custom”，自定义输入框显示该值。
export const graceDaysSelected = (graceDays, fallback = "") => {
  const value = resolveGraceDays(graceDays, fallback);
  if (value === null || value === 7) return "";
  if (value === 0 || value === 30) return String(value);
  return "custom";
};
// 自定义天数输入框的回显值（stage 30-2）：仅当有效宽限期为非预设值时
// 返回该天数，其余情况返回空字符串（输入框隐藏或为空）。
export const graceDaysCustomValue = (graceDays, fallback = "") => {
  const value = resolveGraceDays(graceDays, fallback);
  if (value === null || value === 7 || value === 0 || value === 30) return "";
  return String(value);
};
// 宽限期筛选控件（stage 30-2，28-2 残留）：三档预设下拉 + 自定义天数
// 输入框；输入框仅在选中“自定义天数”时显示，值由 graceDaysCustomValue 回显。
export const graceDaysFilter = (graceDays, fallback = "") => {
  const selected = graceDaysSelected(graceDays, fallback);
  const custom = graceDaysCustomValue(graceDays, fallback);
  return `<span class="grace-days-filter"><select class="select filter-select" data-grace-days-select aria-label="过期宽限期">${options([["", "默认宽限期（7 天）"], ["0", "无宽限期（0 天）"], ["30", "宽限期 30 天"], ["custom", "自定义天数…"]], selected)}</select><input class="input grace-days-custom" type="number" min="0" max="365" step="1" inputmode="numeric" data-grace-days-custom aria-label="自定义宽限期天数" placeholder="输入 0–365 天" value="${e(custom)}" ${selected === "custom" ? "" : "hidden"} /><span class="field-hint" data-grace-days-hint hidden></span></span>`;
};
// 存储对账批大小解析（stage 32-4，29-4 残留）：预设 50/100/200 直接用，
// 1–1000 的非预设整数走自定义输入，其余（缺失/非法）回落默认 100。
const resolveBatchLimit = batchLimit => {
  const value = Number(batchLimit);
  return Number.isInteger(value) && value >= 1 && value <= 1000 ? value : null;
};
// 批大小选择器回显（stage 32-4）：预设值选中对应档，非预设有效值选中
// “自定义数量”，缺失/非法回落默认 100。
export const batchLimitSelected = batchLimit => {
  const value = resolveBatchLimit(batchLimit);
  if (value === null || value === 100) return "100";
  if (value === 50 || value === 200) return String(value);
  return "custom";
};
// 自定义批大小输入框的回显值（stage 32-4）：仅当有效批大小为非预设值时
// 返回该数量，其余情况返回空字符串（输入框隐藏或为空）。
export const batchLimitCustomValue = batchLimit => {
  const value = resolveBatchLimit(batchLimit);
  if (value === null || value === 50 || value === 100 || value === 200) return "";
  return String(value);
};
// 批大小选择控件（stage 32-4，29-4 残留）：三档预设下拉 + 自定义数量
// 输入框（1–1000，后端 limit 上限）；输入框仅在选中“自定义数量”时显示，
// 值由 batchLimitCustomValue 回显；分批提示联动见 events.js。
export const batchLimitField = (batchLimit, orphanCount = 0) => {
  const selected = batchLimitSelected(batchLimit);
  const custom = batchLimitCustomValue(batchLimit);
  return `<div class="field"><label for="live-batch_limit">每批清理数量</label><span class="batch-limit-filter"><select id="live-batch_limit" class="select" name="batch_limit" data-batch-limit data-orphan-count="${e(orphanCount)}">${options([["50", "50 个"], ["100", "100 个"], ["200", "200 个"], ["custom", "自定义数量…"]], selected)}</select><input class="input batch-limit-custom" type="number" min="1" max="1000" step="1" inputmode="numeric" name="batch_limit_custom" data-batch-limit-custom aria-label="自定义每批清理数量" placeholder="输入 1–1000 个" value="${e(custom)}" ${selected === "custom" ? "" : "hidden"} /><span class="field-hint" data-batch-limit-hint hidden></span></span></div>`;
};
export const taskOptions = selected => options(Object.entries(TASKS), selected);
export const input = (label, name, value = "", attrs = "") => `<div class="field"><label for="live-${e(name)}">${e(label)}</label><input id="live-${e(name)}" class="input" name="${e(name)}" value="${e(value)}" ${attrs} /></div>`;
export const select = (label, name, content, attrs = "") => `<div class="field"><label for="live-${e(name)}">${e(label)}</label><select id="live-${e(name)}" class="select" name="${e(name)}" ${attrs}>${content}</select></div>`;
export const description = value => `<div class="field"><label for="live-description">说明</label><textarea id="live-description" class="textarea" name="description" rows="3" maxlength="2000">${e(value || "")}</textarea></div>`;
export function table(headings, rows, empty = "暂无记录") {
  return rows.length ? card(tableBare(headings, rows), "live-table")
    : `<div class="empty-state"><div class="empty-icon">${icon("data", 24)}</div><h3>${e(empty)}</h3></div>`;
}
// 无框表格体（56-3）：只输出 .table-scroll 包裹的 <table>，不套 .card 外框，
// 供 sectionCard 内的表格使用，避免卡片嵌套卡片；空态仍走 table() 的口径，
// 调用方自行在无行时渲染空态。table() 内部复用同一实现，输出逐字不变。
export function tableBare(headings, rows) {
  return `<div class="table-scroll"><table class="table"><thead><tr>${headings.map(head => `<th>${e(head)}</th>`).join("")}</tr></thead><tbody>${rows.map(cells => `<tr>${cells.map(cell => `<td>${cellHtml(cell)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}
export function pager(pagination, unit = "条") {
  if (!pagination) return "";
  const { total, page, page_size: size } = pagination;
  return `<div class="live-pager"><span>共 ${total} ${e(unit)}</span>${btn("上一页", "page", page - 1, "secondary", page <= 1)}<span>${page} / ${Math.max(1, Math.ceil(total / size))}</span>${btn("下一页", "page", page + 1, "secondary", page * size >= total)}</div>`;
}
// 游标翻页器（stage 31-2，审计列表）：不含 total——游标分页不做全量计数；
// 只显示当前页码与每页条数，下一页按钮的 data-id 即后端返回的不透明游标，
// 上一页走内存里的游标栈（events.js 的 audit-page 处理），无总页数概念。
export function cursorPager(pagination) {
  if (!pagination) return "";
  const { page, page_size: size, next_cursor: next, has_more: more } = pagination;
  return `<div class="live-pager"><span>每页 ${size} 条</span>${btn("上一页", "audit-page", "prev", "secondary", page <= 1)}<span>第 ${page} 页</span>${btn("下一页", "audit-page", next || "", "secondary", !more)}</div>`;
}
export function toolbar(q = "", extra = "", placeholder = "搜索名称或账号") {
  return `<div class="toolbar"><form class="toolbar-left live-search" data-form="search"><div class="search-field">${icon("search", 16)}<input class="input" name="q" type="search" maxlength="100" aria-label="${e(placeholder)}" placeholder="${e(placeholder)}" value="${e(q)}" /></div><button class="btn btn-secondary" type="submit">搜索</button>${q ? btn("清空", "clear-search") : ""}</form><div class="heading-actions">${extra}${btn("刷新", "refresh")}</div></div>`;
}
export function fieldsInfo(values) {
  return `<dl class="info-list live-info">${values.map(([key, value]) => `<div><dt>${e(key)}</dt><dd>${value}</dd></div>`).join("")}</dl>`;
}
export const can = (ctx, action) => (ctx.access?.actions || []).includes(action);
export function workspaceRequired(ctx) {
  return `<div class="empty-state"><h3>请选择工作空间</h3>${ctx.session.access.actions.includes("workspaces.create") ? btn("创建工作空间", "modal", "workspace-new", "primary") : ""}</div>`;
}
