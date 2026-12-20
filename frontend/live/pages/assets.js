import { badge, btn, can, date, e, fieldsInfo, link, pageHeader, pager, raw, STATUS, table, tag, TASKS, toolbar, workspaceRequired } from "../components.js?v=stage20a-2";
import { renderAssetCatalog } from "../catalog.js?v=stage20a-2";

export function renderAssets(kind, ctx) {
  if (!ctx.path?.startsWith("/admin/")) return renderAssetCatalog(kind, ctx);
  const models = kind === "models";
  const title = models ? "模型仓库" : "数据集";
  const actions = can(ctx, `${kind}.write`) ? btn(models ? "新增模型" : "新增数据集", "modal", models ? "model-new" : "dataset-new", "primary", !ctx.workspace) : "";
  if (!ctx.workspace) return pageHeader(title) + workspaceRequired(ctx);
  const rows = (ctx.data.data || []).map(item => [raw(link(item.name, `/${kind}/${item.id}`)), raw(tag(TASKS[item.task_type])),
    ...(models ? [ctx.templates.find(t => t.id === item.trainer_id)?.name || item.trainer_id, raw(`<span class="live-source" title="${e(item.source_ref)}">${e(item.source_ref)}</span>`)] : [raw(tag("版本管理"))]),
    date(item.created_at), can(ctx, `${kind}.write`) ? raw(btn("编辑", "edit-asset", item.id)) : "—"]);
  return pageHeader(title, "", actions) + toolbar(ctx.q) + table(models ? ["模型名称", "任务", "训练模板", "模型来源", "登记时间", "操作"] : ["数据集名称", "任务", "内容", "登记时间", "操作"], rows) + pager(ctx.data.pagination);
}

export function weightUpload(form, versions = []) {
  const name = String(form.get("version") || "").trim(), file = form.get("file");
  if (!name || name.length > 64) throw new Error("版本号需为 1～64 个字符");
  if (!file?.size) throw new Error("请选择权重包，不能上传空文件");
  if (!file.name.toLowerCase().endsWith(".zip")) throw new Error("权重包须为 .zip 文件");
  if (file.size > 64 * 1024 * 1024) throw new Error("权重包不能超过 64 MiB");
  if (versions.some(row => row.version === name)) throw new Error("该模型已有同名版本，请更换版本号");
  const upload = new FormData();
  upload.set("version", name);
  upload.set("file", file);
  return upload;
}

function modelVersionRow(ctx, model, version) {
  const available = version.status === "available";
  const trained = available && version.source_ref.startsWith("artifact://");
  const uploaded = available && version.source_ref === `upload://${version.id}`;
  const base = `/api/v1/workspaces/${encodeURIComponent(ctx.workspace.id)}`;
  const source = trained ? "/runs/" + encodeURIComponent(version.source_ref.slice("artifact://".length)) : "";
  const actions = [];
  let download;
  if (trained && can(ctx, "training.read")) {
    actions.push(link("来源训练", source + "?tab=outputs"));
    download = base + "/jobs/" + encodeURIComponent(version.source_ref.slice("artifact://".length)) + "/artifact";
  }
  if (uploaded) download = `${base}/models/${encodeURIComponent(model.id)}/versions/${encodeURIComponent(version.id)}/download`;
  if (download && can(ctx, "models.download")) actions.push(`<a class="entity-link" href="${e(download)}">下载权重</a>`);
  const query = "?model_version_id=" + encodeURIComponent(version.id);
  if (available && can(ctx, "training.read")) actions.push(link("评估记录", "/evaluation" + query));
  if (available && can(ctx, "services.read")) actions.push(link("关联服务", "/services" + query));
  if (!model.archived && can(ctx, "training.write")) actions.push(link("新建训练", "/train/new?model_version=" + encodeURIComponent(version.id)));
  const origin = trained ? "训练产物" : uploaded ? "上传权重" : version.source_ref;
  return [raw(tag(version.version)), raw(`<span class="live-break">${e(origin)}</span>`),
    version.size_bytes == null ? "—" : `${(version.size_bytes / 1024).toFixed(1)} KiB`,
    raw(badge(available ? "可训练" : "已登记")), date(version.created_at),
    raw(`<div class="live-row-actions">${actions.join("") || "—"}</div>`)];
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
  const rows = versions.map(version => models
    ? modelVersionRow(ctx, item, version)
    : [raw(tag(`v${version.number}`)), version.filename, version.format.toUpperCase(), version.sample_count, `${(version.size_bytes / 1024).toFixed(1)} KiB`, raw(tag(({train:"训练集",validation:"验证集",test:"测试集"})[version.provenance?.partition] || ({annotation:"人工标注",clean:"数据清洗",augment:"数据增强"})[version.provenance?.operation] || "上传")), raw(badge(STATUS[version.status] || version.status)), raw(`<div class="live-row-actions">${link("浏览样本", `/datasets/${item.id}/samples?version=${version.id}`)}<a class="entity-link" href="/api/v1/workspaces/${ctx.workspace.id}/dataset-versions/${version.id}/download">下载</a>${btn("校验报告", "dataset-report", `${item.id}:${version.id}`)}${write ? btn("处理", "data-new-operation", `clean:${version.id}`) : ""}</div>`)]);
  return `<div class="breadcrumb"><a href="#/${kind}">${models ? "模型仓库" : "数据集"}</a><span>/</span><span>${e(item.name)}</span></div>` +
      pageHeader(item.name, "", actions) + `<div class="live-detail-meta">${tag(TASKS[item.task_type])}${item.archived ? tag('已归档') : ''}</div>` +
    fieldsInfo(metadata) + `<div class="section-heading"><h2>历史版本</h2>${models && (ctx.data.versions?.pagination?.total ?? versions.length) >= 2 ? btn("对比版本", "workflow-compare-versions") : ""}${!models && uploadSupported ? btn("下载模板", "template", item.task_type) : ""}</div>` +
    toolbar(ctx.q, "", models ? "搜索版本、来源或 SHA256" : "搜索文件名、版本号或 SHA256") +
    table(models ? ["版本", "模型来源", "文件大小", "状态", "登记时间", "操作"] : ["版本", "文件", "格式", "样本数", "大小", "来源", "状态", "操作"], rows, ctx.q ? "没有匹配的版本" : "暂无版本") +
    (!models && can(ctx, "training.write") && versions.length && !item.archived ? `<div class="heading-actions console-section-actions"><a class="btn btn-primary" href="#/train/new?dataset_version=${e(versions.at(-1).id)}">新建训练</a></div>` : "") +
    pager(ctx.data.versions?.pagination) + (!models && ctx.data.preview ? renderPreview(ctx.data.preview) : "");
}

export function renderPreview(preview) {
  const keys = Object.keys(preview.samples[0] || {});
  return `<div class="section-heading" id="samples"><h2>样本预览</h2>${tag(`共 ${preview.total} 条`)}</div>` +
    table(keys, preview.samples.map(row => keys.map(key => raw(`<div class="live-sample">${e(row[key])}</div>`))));
}
