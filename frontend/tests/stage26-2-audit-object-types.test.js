import test from 'node:test';
import assert from 'node:assert/strict';
import { OBJECT_TYPES, auditObjectTypes, queryDialog } from '../live/query-controls.js';

const auditItem = { path: '/admin/audit', params: [], object_type: 'datasets' };

test('审计筛选弹窗优先用后端下发的对象类型清单', () => {
  const ctx = { auditObjectTypes: [{ code: 'datasets', label: '数据集' }, { code: 'newthing', label: 'newthing' }] };
  const fields = queryDialog({ kind: 'query-filter', item: auditItem }, ctx).fields;
  assert.ok(fields.includes('value="newthing"') && fields.includes('>newthing</option>'), '后端新增首段应出现在下拉里');
  assert.ok(!fields.includes('value="jobs"'), '以后端清单为准，不再混入内置清单');
});

test('后端清单未加载或无效时回落到内置清单', () => {
  for (const ctx of [undefined, {}, { auditObjectTypes: null }, { auditObjectTypes: [] },
                     { auditObjectTypes: [{ code: '', label: '' }] }, { auditObjectTypes: 'datasets' }]) {
    const fields = queryDialog({ kind: 'query-filter', item: auditItem }, ctx).fields;
    assert.ok(fields.includes('value="jobs"') && fields.includes('作业'), '回落清单应含作业对象类型');
    assert.ok(fields.includes('value="datasets" selected'), '已选对象类型应保留');
  }
  assert.deepEqual(auditObjectTypes(undefined), OBJECT_TYPES);
  assert.deepEqual(auditObjectTypes({ auditObjectTypes: [] }), OBJECT_TYPES);
});

test('后端清单只认 code/label 均为非空字符串的条目', () => {
  const ctx = { auditObjectTypes: [{ code: 'jobs', label: '作业' }, { code: '', label: '空' },
                                   { code: 'bad' }, { code: 'x', label: 1 }, null] };
  assert.deepEqual(auditObjectTypes(ctx), [['jobs', '作业']]);
});

test('非审计页筛选弹窗不出现对象类型（后端清单也不影响）', () => {
  const ctx = { auditObjectTypes: [{ code: 'jobs', label: '作业' }] };
  const fields = queryDialog({ kind: 'query-filter', item: { path: '/admin/data', params: [] } }, ctx).fields;
  assert.ok(!fields.includes('name="object_type"') && !fields.includes('对象类型'));
});
