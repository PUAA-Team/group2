import { btn, can, e, link, options, pageHeader, pager, progressBar, tag } from "./components.js?v=stage57-10";
import { autoRefreshControl } from "./auto-refresh.js";

const states = { draft: "草稿", submitted: "待审核", approved: "已通过", rejected: "已退回" };
export function annotationKey(ctx, index) { return `${ctx.workspace.id}/${ctx.data.id}/${index}`; }

export function renderAnnotation(ctx) {
  const data = ctx.data, selected = data.samples.find(sample => sample.index === Number(ctx.params.get("sample"))) || data.samples[0];
  const mutable = data.status === "open" && can(ctx, "datasets.write");
  const reviewed = data.samples.filter(sample => sample.result?.state === "submitted").map(sample => sample.index);
  const approved = data.counts.approved || 0, total = data.counts.total || 0;
  const actions = (mutable && data.can_edit && can(ctx, "assistants.use") ? btn("智能标注", "assistant-annotation-new", data.id) : "") + btn("刷新", "refresh") + (mutable && data.can_review && reviewed.length ? btn("审核本页", "annotation-review-page") : "") + (mutable && data.can_review ? btn("发布版本", "annotation-confirm-publish", data.id, "primary", approved !== total) : "") + autoRefreshControl(ctx);
  const header = `<div class="breadcrumb">${link("在线标注", "/annotation")} / ${e(data.name)}</div>` + pageHeader(data.name, "", actions) + `<div class="toolbar"><div class="heading-actions">${tag(data.dataset.name)}${tag(`v${data.source_version.number}`)}<span class="annotation-progress">${progressBar(total ? Math.round(approved / total * 100) : 0)}已审核 ${approved}/${total}</span>${data.output_version_id ? link("已发布版本", `/datasets/${data.dataset.id}/samples?version=${data.output_version_id}`) : ""}</div></div>`;
  if (!selected) return header + '<div class="empty-state">当前页暂无样本</div>' + pager(data.pagination);
  const result = selected.result, key = annotationKey(ctx, selected.index), draft = ctx.annotationDrafts?.[key];
  const value = draft?.value ?? result?.value ?? selected.source.label ?? selected.source.output ?? "";
  const image = data.dataset.task_type === "image_classification";
  const sft = data.dataset.task_type === "llm_sft";
  const queue = data.samples.map(sample => { const state = sample.result?.state || "draft";
    const label = sample.result?.value ?? sample.source.label ?? sample.source.output ?? "";
    const title = `${states[state]}${label ? ` · ${label}` : " · 未标注"}`;
    return `<a class="annotation-queue-item ${sample.index === selected.index ? "is-active" : ""}" href="#/annotation/${data.id}?page=${ctx.page}&sample=${sample.index}" title="${e(title)}"><span>样本 ${sample.index + 1}</span>${sample.result ? `<span class="annotation-state is-${state}" title="${states[state]}"></span>` : `<span class="annotation-state is-none" title="未标注"></span>`}</a>`; }).join("");
  const content = image ? `<div class="annotation-image"><img src="/api/v1/workspaces/${ctx.workspace.id}/dataset-versions/${data.version_id}/images/${selected.index}" alt="样本${selected.index + 1}"/></div>${selected.source.filename ? `<div class="annotation-file live-source" title="${e(selected.source.filename)}">${e(selected.source.filename)}</div>` : ""}` : sft ? `<h3>指令</h3><div class="annotation-text">${e(selected.source.instruction)}</div><h3>输入</h3><div class="annotation-text">${e(selected.source.input)}</div>` : `<div class="annotation-text">${e(selected.source.text)}</div>`;
  const disabled = !mutable || !data.can_edit;
  const sftFields = sft ? [["instruction", "指令"], ["input", "输入"]].map(([key, label]) => `<label for="annotation-${key}">${label}</label><textarea id="annotation-${key}" class="textarea" name="${key}" rows="3" maxlength="16000" ${key === "instruction" ? "required" : ""} ${disabled ? "disabled" : ""}>${e(draft?.edits?.[key] ?? result?.edits?.[key] ?? selected.source[key] ?? "")}</textarea>`).join("") : "";
  const editor = sftFields + (sft ? `<label for="annotation-value">期望输出</label><textarea id="annotation-value" class="textarea" name="value" rows="10" required maxlength="16000" ${disabled ? "disabled" : ""}>${e(value)}</textarea>` : `<label for="annotation-value">标签</label><select id="annotation-value" class="select" name="value" required ${disabled ? "disabled" : ""}>${options([["", "请选择标签"], ...data.labels.map(label => [label, label])], value)}</select>`);
  return header + `<div class="annotation-workbench"><nav class="annotation-queue" aria-label="样本列表">${queue}</nav><section class="annotation-content"><div class="section-heading"><h2>样本 ${selected.index + 1} / 共 ${total} 个</h2>${tag(result ? states[result.state] : "未标注")}</div>${content}</section><section class="annotation-editor"><form data-form="annotation-result" data-sample-index="${selected.index}" data-revision="${draft?.revision ?? result?.revision ?? 0}"><div class="field">${editor}</div><div class="notice notice-danger" data-annotation-error role="alert" hidden></div>${disabled ? "" : `<div class="annotation-save-actions"><button class="btn btn-secondary" type="submit" value="draft">保存草稿</button><button class="btn btn-primary" type="submit" value="submit">提交审核</button></div>`}</form>${mutable && data.can_review && result?.state === "submitted" ? `<div class="annotation-review-actions">${btn("通过", "annotation-approve", selected.index, "primary")}${btn("退回", "annotation-reject", selected.index)}</div>` : ""}</section></div>` + pager(data.pagination);
}
