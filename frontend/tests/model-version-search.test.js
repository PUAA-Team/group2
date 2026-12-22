import test from "node:test";
import assert from "node:assert/strict";
import { renderAssetDetail } from "../live/pages/assets.js";

test("模型历史版本有专用搜索、清空、空态和分页，数据集入口不变", () => {
  const ctx = { workspace: { id: "space" }, access: { actions: [] }, templates: [], q: "某<版本>",
    data: { item: { id: "model1" }, versions: { data: [], pagination: { total: 30, page: 2, page_size: 20 } } } };
  const html = renderAssetDetail("models", ctx);
  assert.match(html, /搜索版本、来源、ID 或摘要/);
  assert.match(html, /value="某&lt;版本&gt;"/);
  assert.match(html, /清空/);
  assert.match(html, /没有匹配的版本/);
  assert.match(html, /data-action="page"/);
  assert.doesNotMatch(renderAssetDetail("datasets", ctx), /搜索版本、来源/);
});
