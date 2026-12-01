import test from 'node:test';
import assert from 'node:assert/strict';
import { historyHtml } from '../live/governance.js';
import { ASSET_VERSION } from '../live/ui/version.js';

const points = (temperature) => [
  { at: '2026-11-27T00:00:00Z', utilization: 50, used_memory_mb: 12288, memory_mb: 24576, temperature_c: temperature[0] },
  { at: '2026-11-27T00:00:30Z', utilization: 60, used_memory_mb: 13312, memory_mb: 24576, temperature_c: temperature[1] },
];

test('历史监控：温度走第三条线，悬停给 °C，右侧给 °C 刻度', () => {
  const html = historyHtml({ sampling_seconds: 30, points: points([42, 45]) }, 'cuda');
  assert.ok(html.includes('data-line="2">温度</span>'), '应有温度图例');
  assert.ok(html.includes('42.0°C') && html.includes('45.0°C'), '悬停应按 °C 显示温度');
  assert.ok(html.includes('stroke="#b26a00"'), '温度折线应走第三色');
  assert.ok(html.includes('>100°</text>') && html.includes('>0°</text>'), '右侧应有 °C 刻度');
  assert.equal((html.match(/<polyline/g) || []).length, 3, '利用率、显存、温度各一段');
});

test('历史监控：无温度采样时不画温度线、不出温度图例与 °C 刻度', () => {
  const html = historyHtml({ sampling_seconds: 30, points: [
    { at: '2026-11-27T00:00:00Z', utilization: 50, used_memory_mb: 12288, memory_mb: 24576 },
    { at: '2026-11-27T00:00:30Z', utilization: 60, used_memory_mb: 13312, memory_mb: 24576 },
  ] }, 'cuda');
  assert.ok(!html.includes('温度'), 'CPU 设备不报温度时不应出现温度图例');
  assert.ok(!html.includes('°</text>'), '无温度时不应出现右侧 °C 刻度');
  assert.ok(html.includes('50.0%') && html.includes('60.0%'), '利用率线口径不变');
  assert.equal((html.match(/<polyline/g) || []).length, 2, '只剩利用率与显存两段');
});

test('历史监控：温度缺失会断线，其余线不受影响', () => {
  const html = historyHtml({ sampling_seconds: 30, points: [
    { at: '2026-11-27T00:00:00Z', utilization: 50, used_memory_mb: 12288, memory_mb: 24576, temperature_c: 42 },
    { at: '2026-11-27T00:00:30Z', utilization: 60, used_memory_mb: 13312, memory_mb: 24576, temperature_c: null },
    { at: '2026-11-27T00:01:00Z', utilization: 55, used_memory_mb: 12800, memory_mb: 24576, temperature_c: 45 },
  ] }, 'cuda');
  assert.equal((html.match(/<polyline/g) || []).length, 4, '利用率与显存各一段、温度断成两段');
  assert.ok(html.includes('42.0°C') && html.includes('45.0°C'), '有值的温度点仍应显示');
});

test('历史监控：温度超 100°C 夹到顶格，数值仍按实值显示', () => {
  const html = historyHtml({ sampling_seconds: 30, points: points([120, 45]) }, 'cuda');
  assert.ok(html.includes('120.0°C'), '悬停仍按实值显示');
  assert.ok(html.includes('cy="28"'), '120°C 应夹到与 100 同一顶格高度');
});

test('缓存版本：ASSET_VERSION 已 bump 到 stage57-10', () => {
  assert.equal(ASSET_VERSION, 'stage57-10');
});
