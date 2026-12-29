import { badge, breadcrumb, btn, can, DATASET_TASKS, date, e, fieldsInfo, link, pageHeader, pager, raw, datasetStatus, table, tag, TASKS, toolbar, workspaceRequired } from "../components.js?v=stage22a-sample-scroll-2";
import { renderAssetCatalog } from "../catalog.js?v=stage22a-sample-scroll-2";

export function renderAssets(kind, ctx) {
  if (!ctx.path?.startsWith("/admin/")) return renderAssetCatalog(kind, ctx);
  const models = kind === "models";
  const title = models ? "模型仓库" : "数据集";
  const actions = can(ctx, `${kind}.write`) ? btn(models ? "新增模型" : "新增数据集", "modal", models ? "model-new" : "dataset-new", "primary", !ctx.workspace) : "";
  if (!ctx.workspace) return pageHeader(title) + workspaceRequired(ctx);
  const rows = (ctx.data.data || []).map(item => [raw(link(item.name, `/${kind}/${item.id}`)), raw(tag((models ? TASKS : DATASET_TASKS)[item.task_type])),
    ...(models ? [ctx.templates.find(t => t.id === item.trainer_id)?.name || item.trainer_id, raw(`<span class="live-source" title="${e(item.source_ref)}">${e(item.source_ref)}</span>`)] : [raw(tag("版本管理"))]),
    date(item.created_at), can(ctx, `${kind}.write`) ? raw(btn("编辑", "edit-asset", item.id)) : "—"]);
  return pageHeader(title, "", actions) + toolbar(ctx.q) + table(models ? ["模型名称", "任务", "训练模板", "模型来源", "登记时间", "操作"] : ["数据集名称", "任务", "内容", "登记时间", "操作"], rows) + pager(ctx.data.pagination);
}

function obsActions(ctx, item, version, write) {
  if (!version.obs_enabled) return "";
  const verified = version.obs_verified_at;
  const link = verified ? `<a class="btn btn-secondary" title="上次校验 ${e(date(verified))}" href="/api/v1/workspaces/${e(ctx.workspace.id)}/datasets/${e(item.id)}/versions/${e(version.id)}/obs-backup">下载云端副本</a>` : "";
  const backup = write && !item.archived ? btn(verified ? "重新备份" : "备份至 OBS", "data-obs-backup", version.id) : "";
  return link + backup;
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
  const trainableVersion = models ? versions.at(-1) : (ctx.data.trainingVersions || versions).filter(version => version.status === 'available' && !['validation', 'test'].includes(version.provenance?.partition)).sort((a, b) => a.number - b.number).at(-1);
  const rows = versions.map(version => models
    ? [raw(tag(version.version)), raw(`<span class="live-break">${e(version.source_ref)}</span>`), version.size_bytes == null ? "—" : `${(version.size_bytes / 1024).toFixed(1)} KiB`, raw(badge(version.status === "available" ? "可训练" : "已登记")), date(version.created_at)]
    : [raw(tag(`v${version.number}`)), version.filename, version.format.toUpperCase(), version.sample_count, `${(version.size_bytes / 1024).toFixed(1)} KiB`, raw(tag(({train:"训练集",validation:"验证集",test:"测试集"})[version.provenance?.partition] || ({annotation:"人工标注",clean:"数据清洗",augment:"数据增强"})[version.provenance?.operation] || "上传")), raw(badge(datasetStatus(version))), raw(`<div class="live-row-actions"><a class="btn btn-secondary" href="#/datasets/${e(item.id)}/samples?version=${e(version.id)}">浏览样本</a><a class="btn btn-secondary" href="/api/v1/workspaces/${e(ctx.workspace.id)}/dataset-versions/${e(version.id)}/download">下载</a>${btn("校验报告", "dataset-report", `${item.id}:${version.id}`)}${write && item.task_type !== "image_segmentation" ? btn("处理", "data-new-operation", `clean:${version.id}`) : ""}${obsActions(ctx, item, version, write)}</div>`)]);
  return breadcrumb([[models ? "模型仓库" : "数据集", `/${kind}`], [item.name]]) +
      pageHeader(item.name, "", actions) + `<div class="live-detail-meta">${tag((models ? TASKS : DATASET_TASKS)[item.task_type])}${item.archived ? tag('已归档') : ''}</div>` +
    fieldsInfo(metadata) + `<div class="section-heading"><h2>历史版本</h2>${!models && uploadSupported ? btn("下载模板", "template", item.task_type) : ""}</div>` +
    (models ? toolbar(ctx.q, "", "搜索版本、来源、ID 或摘要") : "") +
    table(models ? ["版本", "模型来源", "文件大小", "状态", "登记时间"] : ["版本", "文件", "格式", "样本数", "大小", "来源", "状态", "操作"], rows, models && ctx.q ? "没有匹配的版本" : "暂无版本") +
    (!models && item.task_type === "text_multilabel" ? '<div class="notice">多标签数据已可导入和处理；训练、评估与推理需接入对应模型和训练器。</div>' : "") +
    (can(ctx, "training.write") && trainableVersion && !item.archived && (models || item.task_type !== "text_multilabel") ? `<div class="heading-actions console-section-actions"><a class="btn btn-primary" href="#/train/new?${models ? "model_version" : "dataset_version"}=${e(trainableVersion.id)}">新建训练</a></div>` : "") +
    pager(ctx.data.versions?.pagination) + (!models && ctx.data.preview ? renderPreview(ctx.data.preview, item.task_type === "image_segmentation" ? ctx.workspace.id : null) : "");
}

export function renderPreview(preview, segmentationWorkspace = null) {
  if (segmentationWorkspace) {
    const base = `/api/v1/workspaces/${encodeURIComponent(segmentationWorkspace)}/dataset-versions/${encodeURIComponent(preview.version_id)}/segmentation`;
    return `<div class="section-heading" id="samples"><h2>图像和掩码配对</h2>${tag(`共 ${preview.total} 对`)}</div><div class="seg-grid">${preview.samples.slice(0, 6).map((row,index) => `<figure><div class="seg-pair"><img alt="原图" src="${base}/${index}/image" loading="lazy"><img alt="标注掩码" src="${base}/${index}/mask" loading="lazy"></div><figcaption>${e(row.filename)} · ${e(row.width)} × ${e(row.height)}</figcaption></figure>`).join("")}</div>`;
  }
  const keys = Object.keys(preview.samples[0] || {});
  return `<div class="section-heading" id="samples"><h2>样本预览</h2>${tag(`共 ${preview.total} 条`)}</div>` +
    table(keys, preview.samples.map(row => keys.map(key => raw(`<div class="live-sample">${e(row[key])}</div>`))));
}
