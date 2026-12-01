import { badge, btn, can, date, dsMetaGrid, dsPageHeader, e, link, pager, raw, sectionCard, STATUS, table, tableBare, tag, TASKS, toolbar, workspaceRequired } from "../components.js?v=stage57-10";
import { renderAssetCatalog } from "../catalog.js?v=stage57-10";

// 文件大小中文：B / KiB / MiB；缺失或非法返回 "—"，不输出 NaN。
export function formatSize(bytes) {
  if (bytes == null || !Number.isFinite(Number(bytes)) || Number(bytes) < 0) return "—";
  const value = Number(bytes);
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KiB`;
  return `${(value / 1024 / 1024).toFixed(2)} MiB`;
}

export function renderAssets(kind, ctx) {
  if (!ctx.path?.startsWith("/admin/")) return renderAssetCatalog(kind, ctx);
  const models = kind === "models";
  const title = models ? "模型仓库" : "数据集";
  const actions = can(ctx, `${kind}.write`) ? btn(models ? "新增模型" : "新增数据集", "modal", models ? "model-new" : "dataset-new", "primary", !ctx.workspace) : "";
  if (!ctx.workspace) return dsPageHeader(title) + workspaceRequired(ctx);
  const rows = (ctx.data.data || []).map(item => [raw(link(item.name, `/${kind}/${item.id}`)), raw(tag(TASKS[item.task_type])),
    ...(models ? [ctx.templates.find(t => t.id === item.trainer_id)?.name || item.trainer_id, raw(`<span class="live-source" title="${e(item.source_ref)}">${e(item.source_ref)}</span>`)] : [item.latest_version ? `v${item.latest_version.number} · ${item.latest_version.sample_count ?? "—"} 样本` : raw(tag("版本管理"))]),
    date(item.created_at), can(ctx, `${kind}.write`) ? raw(btn("编辑", "edit-asset", item.id)) : "—"]);
  const headings = models ? ["模型名称", "任务", "训练模板", "模型来源", "登记时间", "操作"] : ["数据集名称", "任务", "内容", "登记时间", "操作"];
  const total = ctx.data.pagination?.total ?? rows.length;
  return dsPageHeader(title, `共 ${total} 个${models ? "模型" : "数据集"}`, actions) + `<div class="ds-filter-bar">${toolbar(ctx.q)}</div>` +
    (rows.length ? `<div class="ds-resource-table">${sectionCard(models ? "模型列表" : "数据集列表", tableBare(headings, rows), "", false)}</div>` : table(headings, [], "暂无记录")) + pager(ctx.data.pagination);
}

export function renderAssetDetail(kind, ctx) {
  const item = ctx.data.item;
  const models = kind === "models";
  const write = can(ctx, `${kind}.write`);
  const uploadSupported = true;
  const versions = ctx.data.versions?.data || [];
  const actions = write ? btn("编辑", "edit-asset", item.id) + btn(item.archived ? '恢复' : '归档', 'gov-archive', item.id) + (item.archived ? btn('删除', 'gov-delete', item.id, 'danger') : models ? btn("上传权重", "modal", "model-upload") + btn("登记版本", "modal", "model-version", "primary") : `<a class="btn btn-primary" href="#/datasets/new?dataset=${e(item.id)}">导入版本</a>`) : "";
  const metadata = [["登记时间", e(date(item.created_at))]];
  if (models) metadata.push(["训练模板", e(ctx.templates.find(t => t.id === item.trainer_id)?.name || item.trainer_id)], ["模型来源", `<span class="live-break">${e(item.source_ref)}</span>`]);
  if (item.description) metadata.push(["说明", e(item.description)]);
  const latest = versions.at(-1);
  const totalBytes = versions.reduce((sum, version) => sum + (version.size_bytes || 0), 0);
  // 汇总条保留 .console-summary-three 结构（22-4 口径）与三列数字，只加
  // .ds-asset-summary 修饰类走新卡片样式；数值仍为 <strong>，断言不变。
  const summary = models
    ? `<div class="console-summary console-summary-three ds-asset-summary"><div><span>版本数</span><strong>${versions.length}</strong></div><div><span>最新版本</span><strong>${e(latest?.version || "未登记")}</strong></div><div><span>最新状态</span><strong>${latest ? (latest.status === "available" ? "可训练" : "已登记") : "—"}</strong></div></div>`
    : `<div class="console-summary console-summary-three ds-asset-summary"><div><span>最新版本</span><strong>${latest ? `v${latest.number}` : "无版本"}</strong></div><div><span>样本总数</span><strong>${versions.reduce((sum, version) => sum + (version.sample_count || 0), 0)}</strong></div><div><span>文件总大小</span><strong>${formatSize(totalBytes)}</strong></div></div>`;
  const rows = versions.map(version => models
    ? [raw(tag(version.version)), raw(`<span class="live-break">${e(version.source_ref)}</span>`), version.size_bytes == null ? "—" : formatSize(version.size_bytes), raw(badge(version.status === "available" ? "可训练" : "已登记")), date(version.created_at)]
    : [raw(tag(`v${version.number}`)), raw(`<span class="live-source" title="${e(version.filename)}">${e(version.filename)}</span>`), version.format ? version.format.toUpperCase() : "—", version.sample_count ?? "—", formatSize(version.size_bytes), raw(tag(({train:"训练集",validation:"验证集",test:"测试集"})[version.provenance?.partition] || ({annotation:"人工标注",clean:"数据清洗",augment:"数据增强"})[version.provenance?.operation] || "上传")), raw(badge(STATUS[version.status] || version.status)), raw(`<div class="live-row-actions">${link("浏览样本", `/datasets/${item.id}/samples?version=${version.id}`)}<a class="entity-link" href="/api/v1/workspaces/${ctx.workspace.id}/dataset-versions/${version.id}/download">下载</a>${btn("校验报告", "dataset-report", `${item.id}:${version.id}`)}${write ? btn("处理", "data-new-operation", `clean:${version.id}`) : ""}</div>`)]);
  const subtitle = models
    ? `${TASKS[item.task_type]} · ${ctx.templates.find(t => t.id === item.trainer_id)?.name || item.trainer_id}`
    : `${TASKS[item.task_type]} · 最新版本 ${latest ? `v${latest.number}` : "无版本"}`;
  const versionHeadings = models ? ["版本", "模型来源", "文件大小", "状态", "登记时间"] : ["版本", "文件", "格式", "样本数", "大小", "来源", "状态", "操作"];
  return `<div class="breadcrumb"><a href="#/${kind}">${models ? "模型仓库" : "数据集"}</a><span>/</span><span>${e(item.name)}</span></div>` +
      dsPageHeader(item.name, subtitle, actions) + `<div class="live-detail-meta">${tag(TASKS[item.task_type])}${item.archived ? tag('已归档') : ''}</div>` + summary +
    dsMetaGrid(metadata) + sectionCard("历史版本", versions.length ? tableBare(versionHeadings, rows) : table(versionHeadings, [], "暂无版本"), !models && uploadSupported ? btn("下载模板", "template", item.task_type) : "", false) +
    (can(ctx, "training.write") && versions.length && !item.archived ? `<div class="heading-actions console-section-actions"><a class="btn btn-primary" href="#/train/new?${models ? "model_version" : "dataset_version"}=${e(versions.at(-1).id)}">新建训练</a></div>` : "") +
    pager(ctx.data.versions?.pagination) + (!models && ctx.data.preview ? renderPreview(ctx.data.preview) : "");
}

export function renderPreview(preview) {
  const keys = Object.keys(preview.samples[0] || {});
  const rows = preview.samples.map(row => keys.map(key => raw(`<div class="live-sample">${e(row[key])}</div>`)));
  return `<div id="samples">${sectionCard("样本预览", rows.length ? tableBare(keys, rows) : table(keys, [], "暂无记录"), tag(`共 ${preview.total} 条`), false)}</div>`;
}
