import test from "node:test";
import assert from "node:assert/strict";
import { renderAnnotation } from "../live/annotation-view.js";
import { renderAssetDetail } from "../live/pages/assets.js";
import { renderDatasetImport } from "../live/dataset-import.js";
import { renderSampleTable } from "../live/data-workflows.js";

test("多标签数据在导入、浏览及审核时保留多个独立标签", () => {
  const ctx = { workspace: { id: "w" }, page: 1, params: new URLSearchParams(),
    access: { actions: ["datasets.write", "training.write", "assistants.use"] }, data: {} };
  const item = { id: "d", name: "反馈", task_type: "text_multilabel" };
  ctx.data.importTarget = item;
  assert.match(renderDatasetImport(ctx), /text,labels/);
  const source = { text: "体验很好", labels: "a|b" };
  const pagination = { page: 1, page_size: 20, total: 1 };
  const html = renderSampleTable(ctx, { samples: [{ index: 0, ...source }], ...pagination }, item.task_type);
  assert.match(html, />a<\/span>.*>b<\/span>/);
  ctx.data = { dataset: item, samples: [{ index: 0, source }], labels: ["a", "b", "c"], counts: { total: 1 },
    source_version: { number: 1 }, status: "open", can_edit: true, pagination };
  const form = renderAnnotation(ctx);
  assert.equal(form.match(/type="checkbox"[^>]*checked/g).length, 2);
  assert.doesNotMatch(form, /智能标注/);
  ctx.data = { item, versions: { data: [{ number: 1, format: "csv", status: "annotated", size_bytes: 30 }], pagination } };
  const detail = renderAssetDetail("datasets", ctx);
  assert.match(detail, /已标注/);
  assert.doesNotMatch(detail, /新建训练|可训练/);
});
