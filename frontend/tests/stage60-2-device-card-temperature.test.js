import test from 'node:test';
import assert from 'node:assert/strict';
import { renderCompute } from '../live/compute.js';
import { ASSET_VERSION } from '../live/ui/version.js';

// 60-2：设备卡片展示当前温度（57-4 残留）。温度取设备最新采样点的
// temperature_c，与历史时间线同一来源；GPU 缺失显示“—”，CPU 不报
// 温度时不渲染该行；超 100°C 条形夹顶格、数值与悬停仍按实值显示。
const makeNode = (device) => ({ id: 'nod_1', name: 'GPU 开发机', workspace_id: 'wsp_1', status: '在线', slots: 2,
  inventory: { hostname: 'host', platform: 'Windows', cpu_count: 8, memory_mb: 16000, runtime: { cuda_available: true, torch_version: '2.5' } },
  devices: [device] });
const makeCtx = (node) => ({ path: '/monitor', params: new URLSearchParams(), q: '', workspace: { id: 'wsp_1' },
  workspaces: [{ id: 'wsp_1', name: '研发' }],
  session: { user: { is_admin: false }, access: { actions: ['resources.read'] } }, access: { actions: ['resources.read'] },
  data: { data: [node] } });
const gpu = (temperature) => ({ name: 'RTX 4060', kind: 'cuda', present: true, memory_mb: 8192, status: '空闲',
  metrics: { utilization: 50, used_memory_mb: 4096, ...(temperature === undefined ? {} : { temperature_c: temperature }) } });

test('设备卡片：GPU 设备有温度时显示当前温度一行与温度条', () => {
  const node = makeNode(gpu(42));
  const html = renderCompute(makeCtx(node));
  assert.ok(html.includes('当前温度'), '设备卡片应有当前温度一行');
  assert.ok(html.includes('42.0°C'), '温度应按一位小数 + °C 显示（与历史时间线口径一致）');
  assert.ok(html.includes('data-progress="42"'), '温度条应按温度值走 progressBar');
  // 节点详情页设备清单走同一 deviceCards，同样展示当前温度。
  const detail = renderCompute({ ...makeCtx(node), data: { data: [node], detail: node } });
  assert.ok(detail.includes('当前温度') && detail.includes('42.0°C'), '节点详情设备清单同样应展示当前温度');
});

test('设备卡片：GPU 设备缺失温度时显示横线、不编造温度条', () => {
  const device = gpu(undefined);
  device.metrics = { utilization: null };
  const html = renderCompute(makeCtx(makeNode(device)));
  assert.ok(html.includes('当前温度'), 'GPU 设备缺失温度时仍应渲染温度行');
  assert.ok(html.includes('<span>当前温度</span><strong>—</strong>'), '缺失温度应显示横线，不编造数值');
  assert.ok(!html.includes('data-progress'), '缺失温度时不应出现温度条（利用率与显存亦未上报）');
});

test('设备卡片：CPU 设备不报温度时不渲染温度行', () => {
  const node = makeNode({ name: 'Intel Core i9', kind: 'cpu', present: true, memory_mb: 32768, status: '空闲', metrics: {} });
  const html = renderCompute(makeCtx(node));
  assert.ok(!html.includes('当前温度'), 'CPU 设备不报温度时不应出现温度行');
  assert.ok(html.includes('内存'), 'CPU 设备仍应显示内存行');
});

test('设备卡片：温度超 100°C 时条形夹到顶格、数值与悬停仍按实值显示', () => {
  const html = renderCompute(makeCtx(makeNode(gpu(105))));
  assert.ok(html.includes('105.0°C'), '数值应按实值显示');
  assert.ok(html.includes('title="105.0°C"'), '悬停应按实值显示');
  assert.ok(html.includes('data-progress="100"'), '温度条应夹到 100 顶格');
});

test('缓存版本：ASSET_VERSION 已 bump 到 stage60-3', () => {
  assert.equal(ASSET_VERSION, 'stage60-3');
});
