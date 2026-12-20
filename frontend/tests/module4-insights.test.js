import test from "node:test";
import assert from "node:assert/strict";
import { renderResults, renderCallHistory } from "../live/results.js";
import { versionFinder, finderResults } from "../live/version-finder.js";
import { serviceMonitor } from "../live/service-monitor.js";

function compare(items, params = "", task = "text_classification") {
  return renderResults({ path: "/evaluation/compare", workspace: { id: "w" }, params: new URLSearchParams(params),
    data: { items, dataset: { id: "d", name: "样本", number: 2 }, task_type: task } });
}

test("搜索结果按页展示，保留分区且转义版本信息", () => {
  const data = [{ id: "v", name: "样本", number: 3, filename: "<a>.csv", sample_count: 5, provenance: { partition: "test" } }];
  const html = finderResults({ data, pagination: { total: 19, page: 2, page_size: 8 } }, false);
  assert.match(html, /2 \/ 3/);
  assert.match(html, /&lt;a&gt;.csv/);
  assert.match(html, /测试集/);
  assert.match(html, /data-id="3"/);
  assert.match(versionFinder("models", "service"), /搜索全部模型版本/);
  assert.match(finderResults({ data: [] }, true), /没有匹配/);
});

test("趋势遵循版本登记顺序，不修改原表，缺失的指标不跨点连线", () => {
  const items = [3, 1, 2].map(i => ({ id: "j" + i, name: "评估" + i, model_version: "v" + i,
    version_created_at: "2026-01-0" + i, metrics: i === 2 ? { loss: 2 } : { accuracy: (i - 1) / 4, loss: 1 } }));
  const html = compare(items, "baseline=j1");
  const chart = html.slice(html.indexOf("trend-labels"), html.indexOf("metric-comparison"));
  assert.ok(chart.indexOf("v1") < chart.indexOf("v2") && chart.indexOf("v2") < chart.indexOf("v3"));
  const table = html.slice(html.indexOf("metric-comparison"));
  assert.ok(table.indexOf("评估1") < table.indexOf("评估2") && table.indexOf("评估2") < table.indexOf("评估3"));
  assert.match(chart, /0.00%/);
  assert.match(chart, /50.00% · 最优/);
  assert.doesNotMatch(html, /<line |NaN/);
  assert.match(html, /export\?baseline=j1&amp;ids=j3&amp;ids=j1&amp;ids=j2&amp;format=csv/);
  assert.match(html, /format=json/);
  assert.equal(items[0].id, "j3");
  assert.equal((compare(items, "trend_metric=loss").match(/<line /g) || []).length, 2);
});

test("指令微调优先较低困惑度并忽略无效指标参数", () => {
  const html = compare([2, 4].map(n => ({ id: String(n), metrics: { perplexity: n } })), "trend_metric=accuracy", "llm_sft");
  assert.match(html, /困惑度越低越好/);
  assert.match(html, /2 · 最优/);
  assert.doesNotMatch(html, /准确率变化/);
});

test("监控显示超时与队列告警，历史只使用预置异常分类", () => {
  const monitor = { queue_limit: 32, oldest_pending_seconds: 25, timeout_seconds: 30,
    window_minutes: 15, completed: 4, success_rate: 0, failure_counts: { timeout: 3, execution: 1 } };
  const counts = { pending: 32, monitor };
  const html = renderCallHistory({ data: { item: { status: "ready" }, callStatistics: counts,
    callHistory: { data: [{ id: "c", status: "failed", failure_reason: "private-text", result: { error: "private-error" } }] } } });
  assert.match(html, /队列已满/);
  assert.match(html, /请求超时 · 3 次/);
  assert.match(html, /0.0%/);
  assert.doesNotMatch(html, /private-/);
  assert.match(serviceMonitor({ ...counts, pending: 2 }, { status: "ready" }), /接近超时/);
  monitor.lease_expired = true;
  assert.match(serviceMonitor(counts, { status: "ready" }), /租约已过期/);
  assert.doesNotMatch(serviceMonitor(counts, { status: "stopped" }), /租约已过期/);
});
