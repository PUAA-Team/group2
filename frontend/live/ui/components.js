// Stage 56-1 设计基座：共享组件（页面头 / 统计卡片行 / 区块卡片）。
// 与 live/ui/ui.js 的 pageHeader/card/badge/emptyState 互补：ui.js 的旧组件保持原样、
// 供全站继续使用；新组件用 ds- 前缀 class，只在迁移后的页面上出现，侧边栏不动。
// 表格与空态、徽标沿用已有共享口径：table()（live/components.js）、
// emptyState()/badge()（live/ui/ui.js），不再另造一套。
import { badge, card, emptyState, escapeHtml as e, icon } from "./ui.js?v=stage57-10";

export { badge, card, emptyState, icon };

// 页面头：标题 + 可选副标题 + 操作区。副标题为空时不渲染副标题元素。
// 操作区 actions 与旧 pageHeader 同一口径：调用方传入的受信任 HTML 片段。
export function dsPageHeader(title, subtitle = "", actions = "") {
  const sub = subtitle ? `<p class="ds-page-subtitle">${e(subtitle)}</p>` : "";
  return `<div class="ds-page-header"><div class="ds-page-head-text"><h1>${e(title)}</h1>${sub}</div><div class="heading-actions">${actions}</div></div>`;
}

// 统计卡片行：items 为 [label, value, href, hot] 四元组（与总览页 counts 同形）。
// 链接与高亮口径与旧的 .console-summary 逐字一致：href 在前、class 在后，
// hot 且 value > 0 时才加 is-active；value 为 null/undefined 时显示“—”。
// 56-2：按实际项数加列数修饰类（1–4 项分别占满整行，5 项及以上仍为五列），
// 中屏档四项改两列（2×2 行尾不再留白，见 56-1 残留）；修饰类只影响列数与边框。
export function statStrip(items) {
  const list = items || [];
  const modifier = list.length >= 1 && list.length <= 4 ? ` ds-stat-strip--n${list.length}` : "";
  const cards = list.map(([label, value, href, hot]) =>
    `<a href="#${e(href)}"${hot && value > 0 ? ' class="is-active"' : ""}><span>${e(label)}</span><strong>${e(value ?? "—")}</strong></a>`).join("");
  return `<section class="ds-stat-strip${modifier}">${cards}</section>`;
}

// 区块卡片：标题行（标题 + 操作区）+ 内容。标题与操作区均可为空。
// frame=false 时不套 .card 外框（只保留标题行 + 间距），供 table() 这类自带
// 外框的内容使用，避免双层卡片；56-3 作业列表同样走该口径。
export function sectionCard(title, body, actions = "", frame = true) {
  const head = title || actions
    ? `<div class="ds-section-card-head">${title ? `<h2>${e(title)}</h2>` : "<span></span>"}<div class="heading-actions">${actions}</div></div>`
    : "";
  return frame ? `<section class="card ds-section-card">${head}${body}</section>` : `<section class="ds-section">${head}${body}</section>`;
}

// 节点卡片（56-5，节点与资源页）：标题区为调用方传入的受信任 HTML
// （节点名链接 + 状态徽标 + 演示节点徽标），操作区为按钮 HTML，内容区
// 为元数据网格 + 设备卡片等受信任 HTML；标题与操作区均可为空。
// 与 sectionCard 不同：标题不转义（需放链接与徽标），且卡片本身带
// .ds-node-card 修饰类供设备卡片间距收口；侧边栏不动。
export function dsNodeCard(titleHtml, bodyHtml, actions = "") {
  const head = titleHtml || actions
    ? `<div class="ds-node-card-head"><h2>${titleHtml}</h2><div class="heading-actions">${actions}</div></div>`
    : "";
  return `<article class="card ds-node-card">${head}${bodyHtml}</article>`;
}

// 元数据网格（56-3，详情页头下方的关键信息区）：标签在上、值在下，四列
// 网格；与 fieldsInfo 同一口径——标签转义、值是调用方传入的受信任 HTML
// 片段（badge()/tag()/e() 后的结果），不二次转义。缺失值调用方自行写“—”。
export function dsMetaGrid(items) {
  const list = items || [];
  return `<dl class="ds-meta-grid">${list.map(([label, value]) => `<div><dt>${e(label)}</dt><dd>${value}</dd></div>`).join("")}</dl>`;
}

// 作业详情 hero 带（58-3，取代 56-3 的 dsMetaGrid）：左侧为状态徽标 +
// 关键事实行（任务类型 · 模型 · 数据 · 设备 · 创建时间），右侧为关键数字
// （已完成时为准确率/F1/Loss，运行中时为已用时长/进度）；与总览页的
// ds-dash-hero 同一视觉语言（大数字 + 弱化标签），但为详情页单条横带。
// statusHtml 与 factsHtml 为调用方传入的受信任 HTML，numbers 为
// [标签, 值] 二元组（标签转义、值按受信任 HTML 原样输出）。
export function dsJobHero(statusHtml, factsHtml, numbers = []) {
  const nums = numbers.length
    ? `<div class="ds-job-hero-numbers">${numbers.map(([label, value]) => `<div><strong>${value}</strong><span>${e(label)}</span></div>`).join("")}</div>`
    : "";
  return `<section class="ds-job-hero"><div class="ds-job-hero-main">${statusHtml}${factsHtml ? `<div class="ds-job-hero-facts">${factsHtml}</div>` : ""}</div>${nums}</section>`;
}
