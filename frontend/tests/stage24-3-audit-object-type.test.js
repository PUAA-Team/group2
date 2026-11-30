import test from 'node:test';
import assert from 'node:assert/strict';
import { OBJECT_TYPES, auditExport, filterControls, queryDialog, saveQuery } from '../live/query-controls.js';

test('审计筛选弹窗提供对象类型下拉，导出与清除筛选携带同一条件', async () => {
  const item = { path: '/admin/audit', params: [['q', 'jobs'], ['space', 'w1'], ['page', '3']], object_type: 'datasets' };
  const fields = queryDialog({ kind: 'query-filter', item }).fields;
  assert.ok(fields.includes('name="object_type"'), '审计页筛选弹窗应有对象类型下拉');
  assert.ok(fields.includes('value="datasets" selected'), '已选对象类型应保留');
  assert.ok(fields.includes('value="jobs"') && fields.includes('作业'), '下拉应含作业对象类型');
  assert.ok(fields.includes('操作代码') && fields.includes('操作者名称'), '原有筛选字段保留');
  assert.ok(OBJECT_TYPES.some(([value]) => value === 'auth') && OBJECT_TYPES.length >= 20, '对象类型清单应覆盖主要操作代码首段');

  const form = new FormData();
  form.set('creator', '李'); form.set('created_from', '2026-11-01'); form.set('created_to', '2026-11-02');
  form.set('action', 'datasets.create'); form.set('object_type', 'datasets');
  const result = await saveQuery(null, { kind: 'query-filter', item }, form);
  const params = new URLSearchParams(result.destination.split('?')[1]);
  assert.equal(params.get('object_type'), 'datasets');
  assert.equal(params.get('action'), 'datasets.create');
  assert.equal(params.get('page'), null);
  const download = auditExport({ params, q: 'jobs' });
  assert.ok(download.includes('object_type=datasets') && download.includes('action=datasets.create'));
  assert.ok(download.includes('/api/v1/admin/audit-export?'));

  const tags = filterControls({ path: '/admin/audit', params: new URLSearchParams([['object_type', 'datasets']]) });
  assert.ok(tags.includes('对象类型：datasets') && tags.includes('清除筛选'));
});

test('非审计页筛选弹窗不出现对象类型', () => {
  const fields = queryDialog({ kind: 'query-filter', item: { path: '/admin/data', params: [] } }).fields;
  assert.ok(!fields.includes('name="object_type"') && !fields.includes('对象类型'));
  assert.ok(fields.includes('创建人名称'));
});
