// Stage 22-4 数据与模型目录视觉重做：数据集目录默认卡片视图（与模型一致，
// 含视图切换与区分空态）、模型卡片长来源省略、资产详情数字汇总条（最新版本 /
// 样本总数 / 文件总大小）、版本长文件名截断与缺失字段不输出 NaN、标注队列
// 状态圆点替代被隐藏的徽标、表头审核进度条。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { renderAssetCatalog } from "../live/catalog.js";
import { renderAssets, renderAssetDetail, formatSize } from "../live/pages/assets.js";
import { renderAnnotation } from "../live/annotation-view.js";

const workspace = { id: "wsp_1", name: "研发组" };
const base = { workspace, workspaces: [workspace], params: new URLSearchParams(), page: 1, q: "", groups: [],
  session: { user: { id: "usr_1", display_name: "管理", account: "admin", is_admin: true } },
  access: { actions: ["models.write", "datasets.write", "training.write", "assistants.use"], quota: {}, role: "admin" },
  templates: [{ id: "text-classifier-v1", task_type: "text_classification", name: "文本分类" }] };
const LONG = "a".repeat(200);
const pagination = { total: 1, page: 1, page_size: 20 };

function check(html, label) {
  assert.equal(typeof html, "string", `${label} 未返回字符串`);
  assert.ok(!html.includes("undefined"), `${label} 泄露了 undefined`);
  assert.ok(!html.includes("NaN"), `${label} 泄露了 NaN`);
  return html;
}

test("数据集目录：默认卡片视图，含版本、样本数、格式与状态，视图可切列表", () => {
  const datasets = [{ id: "d1", name: "评论数据", task_type: "text_classification", archived: false,
    latest_version: { id: "v1", number: 2, sample_count: 1200, format: "csv", status: "available", created_at: "2026-11-27T00:00:00Z" }, created_at: "2026-11-27T00:00:00Z" }];
  const html = check(renderAssetCatalog("datasets", { ...base, data: { data: datasets, pagination } }), "数据集目录卡片");
  assert.ok(html.includes('class="catalog-grid console-catalog"'), "数据集应默认渲染卡片网格");
  assert.ok(html.includes("评论数据") && html.includes("v2") && html.includes("1200") && html.includes("CSV") && html.includes("可训练"));
  assert.ok(html.includes("导入版本"), "有写权限时卡片应有导入版本入口");
  assert.ok(html.includes("#/datasets?view=list") && html.includes("#/datasets?view=cards"), "视图切换链接应指向数据集目录");
  const list = check(renderAssetCatalog("datasets", { ...base, params: new URLSearchParams("view=list"), data: { data: datasets, pagination } }), "数据集目录列表");
  assert.ok(list.includes("<th>数据集名称</th>") && list.includes("<th>样本数</th>"));
  assert.ok(!list.includes('class="catalog-grid console-catalog"'), "列表视图不应渲染卡片网格");
});

test("目录空态：数据集与模型用区分文案，不再是通用暂无记录", () => {
  const emptyDatasets = renderAssetCatalog("datasets", { ...base, data: { data: [], pagination } });
  assert.ok(emptyDatasets.includes("暂无数据集") && !emptyDatasets.includes("暂无记录"));
  const emptyModels = renderAssetCatalog("models", { ...base, data: { data: [], pagination } });
  assert.ok(emptyModels.includes("暂无模型") && !emptyModels.includes("暂无记录"));
});

test("模型卡片：超长来源用省略号收起，悬停可见完整内容", () => {
  const models = [{ id: "m1", name: "分类模型", task_type: "text_classification", trainer_id: "text-classifier-v1",
    source_ref: `hf://very-long-model-path/${LONG}`, category: "trained", archived: false,
    latest_version: { id: "mv1", version: "v1.0", source_ref: `hf://very-long-model-path/${LONG}` } }];
  const html = check(renderAssetCatalog("models", { ...base, data: { data: models, pagination } }), "模型目录卡片");
  assert.ok(html.includes('class="live-source"'), "模型来源应使用省略样式");
  assert.ok(html.includes(`title="hf://very-long-model-path/${LONG}"`), "悬停应能看到完整来源");
});

test("资产详情：数据集汇总条为最新版本、样本总数与文件总大小", () => {
  const detail = { item: { id: "d1", name: "评论数据", task_type: "text_classification", created_at: "2026-11-27T00:00:00Z" },
    versions: { data: [
      { id: "v1", number: 1, filename: "train.csv", format: "csv", sample_count: 800, size_bytes: 1536, status: "available", provenance: { partition: "train" }, created_at: "2026-11-26T00:00:00Z" },
      { id: "v2", number: 2, filename: LONG, format: null, sample_count: null, size_bytes: null, status: "needs_annotation", provenance: {}, created_at: "2026-11-27T00:00:00Z" },
    ] } };
  const html = check(renderAssetDetail("datasets", { ...base, data: detail }), "数据集详情");
  assert.ok(html.includes("console-summary-three"), "详情应有三列数字汇总条");
  assert.ok(html.includes("最新版本") && html.includes("<strong>v2</strong>"), "汇总条应显示最新版本 v2");
  assert.ok(html.includes("样本总数") && html.includes("<strong>800</strong>"), "样本总数应为各版本之和");
  assert.ok(html.includes("文件总大小") && html.includes("1.5 KiB"), "文件总大小应格式化为 1.5 KiB");
  assert.ok(html.includes(`title="${LONG}"`), "超长文件名应收起并可悬停查看");
  assert.ok(html.includes("待标注"), "缺失格式与大小的版本仍应正常渲染");
});

test("资产详情：模型汇总条为版本数、最新版本与最新状态", () => {
  const detail = { item: { id: "m1", name: "分类模型", task_type: "text_classification", trainer_id: "text-classifier-v1", source_ref: "hf://model", created_at: "2026-11-27T00:00:00Z" },
    versions: { data: [
      { id: "mv1", version: "v1.0", source_ref: "hf://model", size_bytes: 2048, status: "registered", created_at: "2026-11-26T00:00:00Z" },
      { id: "mv2", version: "v1.1", source_ref: "hf://model", size_bytes: 4096, status: "available", created_at: "2026-11-27T00:00:00Z" },
    ] } };
  const html = check(renderAssetDetail("models", { ...base, data: detail }), "模型详情");
  assert.ok(html.includes("版本数") && html.includes("<strong>2</strong>"));
  assert.ok(html.includes("最新版本") && html.includes("<strong>v1.1</strong>"));
  assert.ok(html.includes("最新状态") && html.includes("<strong>可训练</strong>"));
});

test("管理端数据集列表：有最新版本时显示版本与样本数，无版本时保留版本管理", () => {
  const withVersion = [{ id: "d1", name: "评论数据", task_type: "text_classification", created_at: "2026-11-27T00:00:00Z",
    latest_version: { number: 3, sample_count: 100 } }];
  const html = check(renderAssets("datasets", { ...base, path: "/admin/datasets", data: { data: withVersion } }), "管理端数据集列表");
  assert.ok(html.includes("v3 · 100 样本"), "应显示最新版本与样本数");
  assert.ok(!html.includes("版本管理"), "有版本时不应再显示静态版本管理标签");
  const withoutVersion = [{ id: "d2", name: "空数据", task_type: "text_classification", created_at: "2026-11-27T00:00:00Z", latest_version: null }];
  const html2 = check(renderAssets("datasets", { ...base, path: "/admin/datasets", data: { data: withoutVersion } }), "管理端无版本数据集列表");
  assert.ok(html2.includes("版本管理"));
});

test("标注工作台：队列用状态圆点表示进度，表头有审核进度条", () => {
  const ctx = { ...base, path: "/annotation/a1", params: new URLSearchParams(), data: { id: "a1", name: "标注任务", version_id: "v1", status: "open",
    counts: { approved: 1, total: 2 }, can_edit: true, can_review: true,
    dataset: { id: "d1", name: "样本", task_type: "text_classification" }, source_version: { number: 1 }, labels: ["正", "负"],
    samples: [
      { index: 0, source: { text: "好评", label: "" }, result: { state: "approved", value: "正" } },
      { index: 1, source: { text: "差评", label: "" }, result: { state: "submitted", value: "负" } },
      { index: 2, source: { text: "一般", label: "" } },
    ], pagination: { page: 1, page_size: 20, total: 3 } } };
  const html = check(renderAnnotation(ctx), "在线标注");
  assert.ok(html.includes('class="annotation-state is-approved"'), "已通过样本应有绿色圆点");
  assert.ok(html.includes('class="annotation-state is-submitted"'), "待审核样本应有琥珀色圆点");
  assert.ok(html.includes('class="annotation-state is-none"'), "未标注样本应有空心圆点");
  assert.ok(!html.includes("status-label"), "队列里不应再有被 CSS 隐藏的状态徽标");
  assert.ok(html.includes('class="annotation-progress"') && html.includes("已审核 1/2"), "表头应显示已审核 1/2");
  assert.ok(html.includes('data-progress="50"'), "审核进度条应为 50%");
});

test("formatSize：缺失返回横线，B/KiB/MiB 分档正确", () => {
  assert.equal(formatSize(null), "—");
  assert.equal(formatSize(undefined), "—");
  assert.equal(formatSize(500), "500 B");
  assert.equal(formatSize(2048), "2.0 KiB");
  assert.equal(formatSize(3 * 1024 * 1024), "3.00 MiB");
});

test("22-4 样式：卡片来源省略、标注状态圆点与审核进度条规则齐全", () => {
  const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "live", "console.css"), "utf8");
  for (const rule of [".console-card-fields .live-source", ".annotation-state", ".annotation-state.is-approved",
    ".annotation-state.is-submitted", ".annotation-state.is-none", ".annotation-progress"]) {
    assert.ok(css.includes(rule), `console.css 应包含 ${rule}`);
  }
  assert.ok(!css.includes(".annotation-queue .status-label"), "队列徽标隐藏规则应已删除");
});
