import { badge, btn, can, date, description, dsMetaGrid, dsPageHeader, e, input, link, raw, sectionCard, table, tableBare } from './components.js?v=stage57-10';

export function renderProjectDetail(ctx) {
  const item = ctx.data.project, write = can(ctx, 'training.write');
  const actions = write ? btn('修改资料', 'project-edit') + btn(item.archived ? '恢复项目' : '归档项目', 'project-archive') +
    (item.archived ? btn('删除项目', 'project-delete', '', 'danger') : `<a class="btn btn-primary" href="#/train/new?project=${e(item.id)}">新建训练</a>`) : '';
  const jobs = item.recent_jobs || [];
  const subtitle = `训练 ${item.job_count ?? 0} 次 · 活跃 ${item.active_count ?? 0} 个任务`;
  return `<div class="breadcrumb">${link('训练项目', '/projects')}<span>/</span><span>${e(item.name)}</span></div>` + dsPageHeader(item.name, subtitle, actions) +
    dsMetaGrid([['状态', badge(item.archived ? '已归档' : '正常')], ['说明', e(item.description || '—')], ['训练次数', e(item.job_count)],
      ['活跃任务', e(item.active_count)], ['最高准确率', item.best_accuracy == null ? '—' : `${(item.best_accuracy * 100).toFixed(1)}%`], ['创建时间', date(item.created_at)]]) +
    sectionCard("最近实验", jobs.length ? tableBare(['训练任务', '模型', '状态', '创建时间'], jobs.map(job => [raw(link(job.name, '/runs/' + job.id)), job.model_name || '—',
      raw(badge(({ draft: '草稿', queued: '排队中', preparing: '准备中', running: '运行中', succeeded: '已完成', stopped: '已停止', failed: '失败', cancelled: '已取消', stopping: '停止中' })[job.status] || job.status)), date(job.created_at)])) : table(['训练任务', '模型', '状态', '创建时间'], [], '暂无训练任务'), link('全部实验', '/runs?project=' + item.id), false);
}

export function projectDialog(modal) {
  const item = modal.item || {};
  if (['project-new', 'project-edit'].includes(modal.kind)) return { title: modal.kind === 'project-new' ? '新建项目' : '修改项目资料',
    fields: input('项目名称', 'name', item.name || '', 'required maxlength="100"') + description(item.description || '') };
  if (modal.kind === 'project-archive') return { title: item.archived ? '恢复项目' : '归档项目', submit: '确认', fields: `<div>${e(item.name)}</div>` };
  if (modal.kind === 'project-delete') return { title: '彻底删除项目', submit: '确认删除', fields: `<div class="notice">将永久删除已归档项目「${e(item.name)}」，且不可恢复。${item.job_count ? `该项目仍有 ${item.job_count} 个任务记录，删除将被拒绝，请先清理任务。` : ''}</div><label class="check-item"><input type="checkbox" name="confirm_delete" required/>我已知晓：删除后项目不可恢复</label>` };
  return null;
}

export async function projectAction(action, { ctx, openModal }) {
  if (!['project-edit', 'project-archive', 'project-delete'].includes(action)) return false;
  openModal(action, ctx.data.project); return true;
}

export async function saveProject(api, modal, form) {
  if (!['project-new', 'project-edit', 'project-archive', 'project-delete'].includes(modal.kind)) return null;
  const item = modal.item || {}, base = `/workspaces/${modal.workspaceId}/projects`;
  if (modal.kind === 'project-delete') {
    if (!form.has('confirm_delete')) throw new Error('请先勾选确认删除不可恢复');
    await api.request(`${base}/${item.id}`, { method: 'DELETE' });
    return { destination: '/projects' };
  }
  const archive = modal.kind === 'project-archive';
  const result = await api.request(base + (item.id ? '/' + item.id : '') + (archive ? '/archive' : ''), {
    method: item.id && !archive ? 'PATCH' : 'POST', revision: item.revision,
    body: archive ? { archived: !item.archived } : { name: form.get('name'), description: form.get('description') || '' } });
  return modal.kind === 'project-new' ? { destination: '/projects/' + result.data.id } : {};
}
