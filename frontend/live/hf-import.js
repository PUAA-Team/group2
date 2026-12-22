import { can, card, e, input, options, pageHeader, select, TASKS, workspaceRequired } from './components.js?v=stage22a-sample-scroll-2';

import { uploadLimitText } from './dataset-import.js?v=stage22a-sample-scroll-2';

export function renderHfImport(ctx) {
  if (!ctx.workspace) return pageHeader('从 Hugging Face 导入') + workspaceRequired(ctx);
  if (!can(ctx, 'datasets.write')) return pageHeader('无权导入数据');
  const limits = ctx.data?.importLimits;
  const help = limits ? `当前单文件上限 ${uploadLimitText(limits.max_upload_bytes)}，单版本最多 ${new Intl.NumberFormat('zh-CN').format(limits.max_samples)} 条样本（图像归档另有独立限制）。` : '';
  return `<div class="breadcrumb"><a href="#/datasets">数据集</a><span>/</span><span>从 Hugging Face 导入</span></div>` +
    pageHeader('从 Hugging Face 导入') +
    `<form data-form="dataset-hf-import" class="console-wizard-form"><div class="notice notice-danger" data-import-error role="alert" hidden></div>` +
    card(`<div class="card-header"><h2>数据集与文件</h2></div><div class="stack">` +
      input('数据集名称', 'name', '', 'required maxlength="100"') +
      select('任务类型', 'task_type', options(Object.entries(TASKS)), 'required') +
      input('仓库名', 'repo_id', '', 'required maxlength="193" placeholder="组织或用户/数据集名"') +
      input('仓库内文件路径', 'file_path', '', 'required maxlength="240" placeholder="data/train.csv"') +
      input('版本或提交号', 'revision', 'main', 'required maxlength="100"') +
      `<p class="live-help">请填写单个公开文件：文本分类用 CSV、图像分类用 ZIP、指令微调用 JSONL。文件字段需符合对应模板；导入后保留仓库、版本和文件校验信息。${e(help)}</p></div>`) +
    `<div class="console-wizard-footer"><a class="btn btn-secondary" href="#/datasets">取消</a><button class="btn btn-primary" type="submit">导入数据集</button></div></form>`;
}

export async function persistHfImport(api, ctx, form) {
  const body = Object.fromEntries(['name', 'task_type', 'repo_id', 'file_path', 'revision'].map(key => [key, String(form.get(key) || '').trim()]));
  const result = await api.request(`/workspaces/${ctx.workspace.id}/datasets/imports/huggingface`, { method: 'POST', body });
  return `/datasets/${encodeURIComponent(result.data.dataset.id)}`;
}
