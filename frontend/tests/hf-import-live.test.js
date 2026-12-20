import test from 'node:test';
import assert from 'node:assert/strict';

import { renderHfImport, persistHfImport } from '../live/hf-import.js';
import { renderAssetCatalog } from '../live/catalog.js';

const ctx = { workspace: { id: 'w1' }, access: { actions: ['datasets.write'] }, params: new URLSearchParams(), data: { data: [] }, q: '' };

test('数据集目录提供 Hugging Face 导入入口，表单要求具体仓库文件', () => {
  assert.ok(renderAssetCatalog('datasets', ctx).includes('#/datasets/new?source=hf'));
  const html = renderHfImport(ctx);
  assert.ok(html.includes('name="repo_id"') && html.includes('name="file_path"'));
  assert.ok(html.includes('name="revision"') && html.includes('data-form="dataset-hf-import"'));
});

test('外部导入提交单个文件和任务类型并返回新数据集', async () => {
  const form = new FormData();
  for (const [key, value] of Object.entries({ name: '公开样本', task_type: 'text_classification', repo_id: 'team/samples', file_path: 'train.csv', revision: 'main' })) form.set(key, value);
  let sent;
  const destination = await persistHfImport({ async request(path, options) { sent = { path, options }; return { data: { dataset: { id: 'd1' } } }; } }, ctx, form);
  assert.equal(destination, '/datasets/d1');
  assert.equal(sent.path, '/workspaces/w1/datasets/imports/huggingface');
  assert.equal(sent.options.body.file_path, 'train.csv');
});
