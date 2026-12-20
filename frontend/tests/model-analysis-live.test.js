import test from "node:test";
import assert from "node:assert/strict";
import { renderDialog } from "../live/dialogs.js";
import { renderResults, loadResults, renderCallHistory } from "../live/results.js";
import { loadWorkflow } from "../live/workflows.js";
import { renderAssetDetail } from "../live/pages/assets.js";

const ctx = (path, data, query = "") => ({ path, data, page: 1, templates: [], params: new URLSearchParams(query),
  workspace: { id: "w" }, access: { actions: ["training.read", "datasets.read", "models.read"] } });

test("版本差异对比链接保留两个版本，同一哈希和缺失哈希有区别", async () => {
  const versions = ["v1", "v2"].map((id, i) => ({ id, version: "迭代" + i, sha256: "a".repeat(64),
    size_bytes: 1024, status: "available", source_ref: i ? "upload://v2" : "artifact://train" }));
  const c = ctx("/models/m", { item: { id: "m" }, versions: { data: versions } });
  assert.match(renderAssetDetail("models", c), /对比版本/);
  const modal = { kind: "version-compare", item: { versions, left: "v1", right: "v2" } };
  let html = renderDialog(modal, c);
  assert.match(html, /权重文件相同/);
  assert.match(html, /训练产物/);
  assert.match(html, /上传权重/);
  assert.match(html, /model_version_id=v1&amp;model_version_id=v2/);
  versions[1].sha256 = null;
  assert.doesNotMatch(renderDialog(modal, c), /权重文件相同|权重文件不同/);
  const query = "model_version_id=v1&model_version_id=v2";
  const api = { request: async path => {
    assert.deepEqual(new URLSearchParams(path.split("?")[1]).getAll("model_version_id"), ["v1", "v2"]);
    return { data: [] };
  } };
  await loadWorkflow(api, ctx("/evaluation", {}, query));
});

test("切换基准，准确率使用百分点，损失降低为改善，缺项不计算差值", () => {
  const data = { task_type: "text_classification", dataset: {}, items: [
    { id: "one", name: "甲", metrics: { accuracy: 0, loss: 1, macro_f1: 0.7, samples: 16 } },
    { id: "two", name: "乙", metrics: { accuracy: 0.125, loss: 0.25, samples: 16 } }] };
  const c = ctx("/evaluation/compare", data);
  const html = renderResults(c);
  assert.match(html, /\+12.50 个百分点/);
  assert.match(html, /delta-better[^>]*>−0.7500/);
  assert.doesNotMatch(html, /NaN|−0.7000/);
  c.params.set("baseline", "two");
  assert.match(renderResults(c), /delta-worse[^>]*>−12.50 个百分点/);
  data.task_type = "llm_sft";
  assert.doesNotMatch(renderResults(c), /准确率|百分点/);
});

test("错分筛选编码特殊标签，使用匹配数分页，保留未报告提示", async () => {
  const c = ctx("/evaluation/errors/e", { supported: true, job_id: "e", truncated: true, samples: [],
    error_sample_count: 150, reported_count: 100, filtered_count: 0,
    pair_counts: [{ actual: "正&文", predicted: '<b onclick="bad">', total: 5, reported: 0 }] });
  c.params.set("actual", "正&文"); c.params.set("predicted", '<b onclick="bad">');
  await loadResults({ async request(path) {
    const q = new URLSearchParams(path.split("?")[1]);
    assert.equal(q.get("actual"), "正&文"); assert.equal(q.get("predicted"), '<b onclick="bad">');
    return { data: c.data };
  } }, c);
  const html = renderResults(c);
  assert.match(html, /仅保留/);
  assert.match(html, /无匹配/);
  assert.doesNotMatch(html, /<b onclick=|共 100 条/);
});

test("响应趋势只使用近期有效耗时，保留零值，标明失败和无数据", () => {
  const c = ctx("/runs/s", { callStatistics: { latency_samples: [] } });
  assert.match(renderCallHistory(c), /暂无可用耗时/);
  c.data.callStatistics.latency_samples = [0, 0, 80, 100].map((elapsed_ms, i) => ({
    elapsed_ms, completed_at: new Date(1700000000000 + i * 1000).toISOString(), status: i ? "succeeded" : "failed"
  }));
  const html = renderCallHistory(c);
  assert.match(html, /P50[^<]*0 ms/); assert.match(html, /P95[^<]*100 ms/);
  assert.match(html, /latency-failed/);
  c.data.callStatistics.latency_samples.splice(1);
  assert.doesNotMatch(renderCallHistory(c), /NaN|Infinity/);
});
