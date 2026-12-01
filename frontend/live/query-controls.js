import { btn, e, input, options, select, tag } from './components.js?v=stage57-10';

const KEYS = ['creator', 'created_from', 'created_to', 'action', 'object_type'];
const LABELS = { creator: '创建人', created_from: '开始日期', created_to: '结束日期', action: '操作代码', object_type: '对象类型' };
// 审计操作代码首段（对象类型）与中文名；内置回落清单，与后端
// services/audit_object_types.py 的 AUDIT_OBJECT_TYPES 保持一致。
// 正常情况下拉取自 GET /api/v1/admin/audit-object-types（见 auditObjectTypes），
// 接口加载失败或未返回有效清单时才用这份内置清单。
export const OBJECT_TYPES = [['annotations', '标注'], ['assistants', '智能辅助'], ['audit', '审计'], ['auth', '登录注册'],
  ['data_operations', '数据处理'], ['dataset_versions', '数据版本'], ['datasets', '数据集'], ['groups', '用户组'],
  ['invitations', '注册邀请'], ['jobs', '作业'], ['members', '空间成员'], ['model_connections', '模型连接'],
  ['model_versions', '模型版本'], ['models', '模型'], ['parameter_templates', '参数模板'], ['presets', '示例资产'],
  ['projects', '项目'], ['requests', '请求'], ['resources', '计算节点'], ['service_keys', 'API 密钥'], ['services', '在线服务'],
  ['settings', '系统设置'], ['storage', '存储'], ['system', '系统'], ['users', '用户'], ['workspaces', '工作空间']];

// 审计对象类型下拉的取值：优先用进审计页时从后端取回的清单（ctx.auditObjectTypes，
// [{code, label}]），后端新增操作代码首段后无需改前端；接口失败、未加载或
// 返回的不是有效清单时回落到内置 OBJECT_TYPES。
export function auditObjectTypes(ctx) {
  const fromServer = ctx?.auditObjectTypes;
  if (!Array.isArray(fromServer) || !fromServer.length) return OBJECT_TYPES;
  const pairs = fromServer.filter(item => item && typeof item.code === 'string' && item.code && typeof item.label === 'string' && item.label)
    .map(item => [item.code, item.label]);
  return pairs.length ? pairs : OBJECT_TYPES;
}

export function filterControls(ctx) {
  const values = KEYS.filter(key => ctx.params?.get(key)).map(key => tag(`${key === 'creator' && ctx.path === '/admin/audit' ? '操作者' : LABELS[key]}：${ctx.params.get(key)}`)).join('');
  return btn('筛选', 'query-filter') + values + (values ? btn('清除筛选', 'query-clear') : '');
}

export function queryDialog(modal, ctx) {
  if (modal.kind !== 'query-filter') return null;
  const item = modal.item;
  return { title: '筛选条件', submit: '应用筛选', fields: input(item.path === '/admin/audit' ? '操作者名称' : '创建人名称', 'creator', item.creator || '', 'maxlength="100"') +
    `<div class="live-field-grid">${input('开始日期', 'created_from', item.created_from || '', 'type="date"')}${input('结束日期', 'created_to', item.created_to || '', 'type="date"')}</div>` +
    (item.path === '/admin/audit' ? input('操作代码', 'action', item.action || '', 'maxlength="100"') +
      select('对象类型', 'object_type', options([['', '全部对象类型'], ...auditObjectTypes(ctx)], item.object_type || '')) : '') };
}

function destination(item, form) {
  const params = new URLSearchParams(item.params);
  for (const key of KEYS) {
    const value = String(form.get(key) || '').trim(); value ? params.set(key, value) : params.delete(key);
  }
  if (params.get('created_from') && params.get('created_to') && params.get('created_from') > params.get('created_to')) throw new Error('开始日期不能晚于结束日期');
  params.delete('page'); return item.path + (params.size ? '?' + params : '');
}

export async function queryAction(action, { ctx, openModal, navigate }) {
  if (!['query-filter', 'query-clear'].includes(action)) return false;
  const item = { path: ctx.path, params: [...ctx.params], ...Object.fromEntries(KEYS.map(key => [key, ctx.params.get(key) || ''])) };
  if (action === 'query-filter') openModal('query-filter', item);
  else navigate(destination(item, new FormData()));
  return true;
}

export async function saveQuery(api, modal, form) {
  return modal.kind === 'query-filter' ? { destination: destination(modal.item, form) } : null;
}

export function auditExport(ctx) {
  const params = new URLSearchParams();
  for (const key of ['q', 'space', 'status', ...KEYS]) if (ctx.params?.get(key)) params.set(key, ctx.params.get(key));
  if (ctx.q) params.set('q', ctx.q);
  return `<a class="btn btn-secondary" href="/api/v1/admin/audit-export?${e(params.toString())}">导出 CSV</a>`;
}
