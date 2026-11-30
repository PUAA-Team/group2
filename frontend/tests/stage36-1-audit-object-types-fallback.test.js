// Stage 36-1 前端内置回落清单 OBJECT_TYPES 补 requests（35-4 残留）：
// 后端 AUDIT_OBJECT_TYPES 在 35-4 已补 ("requests", "请求") 成为 26 项，
// 前端内置回落清单仍是 25 项、缺 requests；接口加载失败回落时，该首段
// 在筛选下拉里只显示代码本身。本轮补上该条，清单与后端逐字一致。
import test from 'node:test';
import assert from 'node:assert/strict';
import { OBJECT_TYPES, auditObjectTypes, queryDialog } from '../live/query-controls.js';

const BACKEND_LIST = [['annotations', '标注'], ['assistants', '智能辅助'], ['audit', '审计'], ['auth', '登录注册'],
  ['data_operations', '数据处理'], ['dataset_versions', '数据版本'], ['datasets', '数据集'], ['groups', '用户组'],
  ['invitations', '注册邀请'], ['jobs', '作业'], ['members', '空间成员'], ['model_connections', '模型连接'],
  ['model_versions', '模型版本'], ['models', '模型'], ['parameter_templates', '参数模板'], ['presets', '示例资产'],
  ['projects', '项目'], ['requests', '请求'], ['resources', '计算节点'], ['service_keys', 'API 密钥'], ['services', '在线服务'],
  ['settings', '系统设置'], ['storage', '存储'], ['system', '系统'], ['users', '用户'], ['workspaces', '工作空间']];

const auditItem = { path: '/admin/audit', params: [], object_type: 'requests' };

test('内置回落清单与后端清单逐字一致（26 项，含 requests/请求）', () => {
  assert.equal(OBJECT_TYPES.length, 26, '回落清单应为 26 项');
  assert.deepEqual(OBJECT_TYPES, BACKEND_LIST);
});

test('接口加载失败回落时下拉显示中文“请求”而非代码本身', () => {
  for (const ctx of [undefined, {}, { auditObjectTypes: null }, { auditObjectTypes: [] }]) {
    const fields = queryDialog({ kind: 'query-filter', item: auditItem }, ctx).fields;
    assert.ok(fields.includes('value="requests"'), '回落清单应含 requests 选项');
    assert.ok(fields.includes('>请求</option>'), 'requests 应显示中文名“请求”');
    assert.ok(fields.includes('value="requests" selected'), '已选对象类型应保留');
  }
  assert.deepEqual(auditObjectTypes(undefined), OBJECT_TYPES);
});

test('回落清单按字母序排列，无重复首段', () => {
  const codes = OBJECT_TYPES.map(([code]) => code);
  assert.deepEqual(codes, [...codes].sort(), '首段应按字母序排列');
  assert.equal(new Set(codes).size, codes.length, '首段不应重复');
  assert.ok(OBJECT_TYPES.every(([, label]) => typeof label === 'string' && label), '中文名均非空');
});
