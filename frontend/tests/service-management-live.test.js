import test from "node:test";
import assert from "node:assert/strict";
import { loadWorkflow, workflowDialog, saveWorkflow, clearInactiveServiceData } from "../live/workflows.js";
import { renderKeys } from "../live/key-management.js";
import { selectEvaluation } from "../live/results.js";

const context = (path, params = "") => ({ path, workspace: { id: "w" }, params: new URLSearchParams(params),
  access: { actions: ["services.write", "services.read", "models.read"] }, page: 1, q: "", data: {} });

test("只有服务和模型权限时仅请求部署选项，模型下拉可用", async () => {
  const ctx = context("/services");
  const requests = [];
  ctx.data = await loadWorkflow({ async request(path) {
    requests.push(path);
    if (path.endsWith("job-options?models_only=true")) return { data: { models: [
      { id: "v", name: "已训练", version: "v1", status: "available", task_type: "text_classification" }
    ], datasets: [] } };
    return { data: [] };
  } }, ctx);
  assert.ok(requests.some(path => path.endsWith("job-options?models_only=true")));
  const dialog = workflowDialog({ kind: "job-new", item: { kind: "service" } }, ctx);
  assert.match(dialog.fields, /已训练/);
  assert.doesNotMatch(dialog.fields, /dataset_version_id/);
});

test("密钥页按名称和服务筛选并分页，不拉取作业选项，终态服务不能创建新密钥", async () => {
  const ctx = context("/api-keys", "key_service=s&key_status=active");
  ctx.page = 2; ctx.q = "Web & A"; ctx.access.actions.push("datasets.read", "training.read");
  const endpoints = [];
  ctx.data = await loadWorkflow({
    async all(path) { endpoints.push(path); return [{ id: "s", name: "旧服务", status: "stopped" }]; },
    async request(path) {
      endpoints.push(path);
      return { data: [], pagination: { page: 2, page_size: 20, total: 25 } };
    }
  }, ctx);
  assert.equal(endpoints.length, 2);
  const params = new URLSearchParams(endpoints.find(url => url.includes("service-keys")).split("?")[1]);
  assert.deepEqual(Object.fromEntries(params), { status: "active", job_id: "s", page: "2", page_size: "20", q: "Web & A" });
  const html = renderKeys(ctx);
  assert.match(html, /共 25 条/); assert.match(html, /搜索密钥名称/);
  const dialog = workflowDialog({ kind: "key-new" }, ctx);
  assert.ok(dialog.readOnly);
  assert.match(dialog.fields, /服务/);
});

test("更换服务或迟到的创建响应不能让密钥出现在其他页面", async () => {
  const ctx = context("/api-keys", "key_service=s");
  const modal = { kind: "key-new", workspaceId: "w" };
  const form = new FormData(); form.set("job_id", "s");
  const api = { request: async () => ({ data: { key: "one-time", id: "k", job_id: "s" } }) };
  await saveWorkflow(api, modal, form, ctx);
  assert.equal(ctx.generatedKey, "one-time");
  ctx.params.set("key_service", "s2"); clearInactiveServiceData(ctx);
  assert.equal(ctx.generatedKey, null);
  ctx.path = "/services";
  await saveWorkflow(api, modal, form, ctx);
  assert.equal(ctx.generatedKey, null);
});

test("对比前识别配置差异，忽略对象字段顺序，不保留推理正文", () => {
  const ctx = context("/evaluation");
  const item = { status: "succeeded", dataset_version_id: "d", task_type: "text_classification" };
  ctx.data.data = [{ ...item, id: "a", config: { seed: 42, epochs: 2 } },
    { ...item, id: "b", config: { epochs: 2, seed: 42 } }, { ...item, id: "c", config: { seed: 7, epochs: 2 } }];
  assert.equal(selectEvaluation(ctx, "a", true), "");
  assert.equal(selectEvaluation(ctx, "b", true), "");
  assert.match(selectEvaluation(ctx, "c", true), /配置/);
  assert.equal(ctx.evaluationSelection.items.length, 2);
});

test("上传前检查权重包的大小、类型和重复版本号", async () => {
  const { weightUpload } = await import("../live/pages/assets.js");
  const form = new FormData();
  form.set("version", " v1 ");
  form.set("file", new File([], "blank.zip"));
  assert.throws(() => weightUpload(form, []), /空文件/);
  form.set("file", new File(["example"], "wrong.pt"));
  assert.throws(() => weightUpload(form, []), /zip/);
  form.set("file", new File(["example"], "model.ZIP"));
  assert.throws(() => weightUpload(form, [{ version: "v1" }]), /同名版本/);
  assert.equal(weightUpload(form, []).get("version"), "v1");
  assert.throws(() => weightUpload({ get: key => key === "file" ? { name: "a.zip", size: 67108865 } : "v1" }, []), /64 MiB/);
});

test("部署和作业详情优先加载指定版本，保留输入与输出权重", async () => {
  let args;
  const api = { async request(path) {
    if (path.includes("/job-options")) args = new URLSearchParams(path.split("?")[1]);
    if (path.endsWith("/jobs/j")) return { data: {
      kind: "train", model_version_id: "in", output_model_version_id: "out", dataset_version_id: "ds"
    } };
    return { data: [] };
  } };
  await loadWorkflow(api, context("/services", "model_version_id=old"));
  assert.equal(args.get("models_only"), "true");
  assert.deepEqual(args.getAll("model_version_id"), ["old"]);
  const run = context("/runs/j");
  run.access.actions.push("datasets.read");
  await loadWorkflow(api, run);
  assert.deepEqual(args.getAll("model_version_id"), ["in", "out"]);
  assert.equal(args.get("dataset_version_id"), "ds");
});

test("下载权重需要独立授权，模型和训练入口均遵守权限", async () => {
  const { renderAssetDetail } = await import("../live/pages/assets.js");
  const { renderTrainingDetail } = await import("../live/job-detail.js");
  const ctx = context("/models/m");
  ctx.templates = [];
  ctx.access.actions.push("training.read");
  ctx.data = { item: { id: "m" }, versions: { data: [
    { id: "v1", version: "v1", status: "available", source_ref: "upload://v1" },
    { id: "v2", version: "v2", status: "available", source_ref: "artifact://train" }
  ] } };
  const run = { ...ctx, params: new URLSearchParams("tab=outputs"),
    data: { item: { id: "train", artifact_sha256: "a".repeat(64), status: "succeeded" } } };
  assert.doesNotMatch(renderAssetDetail("models", ctx), /下载权重/);
  assert.doesNotMatch(renderTrainingDetail(run), /下载产物/);
  ctx.access.actions.push("models.download");
  assert.equal(renderAssetDetail("models", ctx).match(/下载权重/g).length, 2);
  assert.match(renderTrainingDetail(run), /下载产物/);
});

test("密钥页显示每把密钥的滚动用量和累计结果，不展示调用正文", () => {
  const ctx = context("/api-keys");
  ctx.data = { services: [{ id: "s", name: "测试服务", status: "ready" }], data: [
    { id: "k", name: "测试应用", job_id: "s", recorded_calls: 95, calls_60s: 8, limit_per_minute: 10,
      calls_24h: 52, succeeded: 90, failed: 3, pending: 2, input: "不可公开正文", expires_at: "2099-01-01" }
  ] };
  const html = renderKeys(ctx);
  for (const text of ["近 60 秒", "8 / 10", "近 24 小时 52", "成功 90", "失败 3", "处理中 2"]) assert.ok(html.includes(text));
  assert.doesNotMatch(html, /不可公开正文/);
});
