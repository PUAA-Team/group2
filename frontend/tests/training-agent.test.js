import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { agentPage, agentLoginPath, authLandingPath, assistantReturnPath, assistantView } from "../live/agent-page.js";
import { applyConfig, describeQuery, planQuestion, proposeConfig, sendAgentQuestion, allowedExperimentSteps, experimentRowLinks, downstreamDraft } from "../live/agent-tools.js";

test("默认与个人模型均一次发送，只提交当前问题并使用本次摘要", async () => {
  for (const id of ["shared", "personal"]) {
    const selected = { id, model: "chat", endpoint: "https://example.org/v1" };
    const turn = { question: "给我一份短训练配置建议" };
    const calls = [];
    const api = { async request(path, options) {
      calls.push([path, options.method, options.body]);
      return { data: { id: "new", input_digest: "digest", preview: { connection: selected } } };
    } };
    await sendAgentQuestion(api, "/requests", selected, turn, new AbortController().signal);
    assert.equal(turn.requestId, "new");
    assert.deepEqual(calls, [
      ["/requests", "POST", { purpose: "agent", question: turn.question, connection_id: id }],
      ["/requests/new/confirm", "POST", { input_digest: "digest" }],
    ]);
  }
});

test("发送途中停止或目标模型变更时不入队", async () => {
  const selected = { id: "personal", model: "chat", endpoint: "https://example.org/v1" };
  for (const reason of ["abort", "endpoint", "model", "id"]) {
    const controller = new AbortController();
    let calls = 0;
    const api = { async request() {
      calls++;
      if (reason === "abort") controller.abort();
      return { data: { id: "new", preview: { connection: { ...selected, [reason]: "changed" } } } };
    } };
    const send = sendAgentQuestion(api, "/requests", selected, { question: "最近的任务" }, controller.signal);
    if (reason === "abort") await send;
    else await assert.rejects(send, /未发送/);
    assert.equal(calls, 1);
  }
});

test("工具按问题取数，追问使用原顺序，限制最多十项", () => {
  assert.deepEqual(planQuestion("分析最近五次失败任务"), { tool: "failed", limit: 5 });
  assert.equal(planQuestion("最近 100 项训练").limit, 10);
  assert.equal(planQuestion("我的训练为什么在排队？").tool, "queued");
  assert.equal(planQuestion("还有多少空闲 GPU？").tool, "resources");
  assert.equal(planQuestion("显存不足").tool, "failed");
  assert.equal(planQuestion("试跑").tool, "configure");
  assert.equal(planQuestion("停止这个任务").tool, "blocked");
  assert.equal(planQuestion("诊断当前任务", [], "j").job_id, "j");
  assert.equal(planQuestion("第二个为什么失败", [{ id: "j" }, { id: "k" }]).job_id, "k");
  assert.equal(planQuestion("第九条").tool, "unknownJob");
});

test("批量诊断逐条保留证据和截断范围，加载失败不推荐改批量", () => {
  const row = { name: "训练", status: "failed", kind: "train", device_kind: "cuda", config: { batch_size: 8 } };
  const answer = describeQuery({ tool: "failed", total: 8, rows: ["training", "model_loading"].map(failure_stage =>
    ({ ...row, result: { failure_stage, failure_code: "OUT_OF_MEMORY" } })) });
  assert.match(answer.text, /找到 8 项，列出最近 2 项/);
  assert.equal(answer.trace.count, 2);
  assert.equal(answer.rows[0].diagnosis.batch, 4);
  assert.equal(answer.rows[1].diagnosis.batch, null);
  assert.match(answer.rows[0].diagnosis.advice, /显存/);
  assert.match(describeQuery({ tool: "active", rows: [], total: 0 }).text, /没有/);
});

test("确认前保持原值，确认后仅变更允许的字段，防止旧建议覆盖新表单", () => {
  const draft = { values: { epochs: 5, batch_size: 8, learning_rate: 0.01, node_id: "node" } };
  const plan = proposeConfig("批量设为 4，学习率 0.001，轮数改为 2", draft);
  assert.equal(plan.changes.length, 3);
  assert.equal(draft.values.batch_size, 8);
  assert.throws(() => applyConfig(plan, draft, structuredClone(draft)), /已变化/);
  draft.values.epochs = 9;
  assert.throws(() => applyConfig(plan, draft, draft), /已变化/);
  draft.values.epochs = 5;
  applyConfig(plan, draft, draft);
  assert.deepEqual(draft.values, { epochs: 2, batch_size: 4, learning_rate: 0.001, node_id: "node" });
  assert.equal(draft.dirty, true);
  assert.throws(() => applyConfig(plan, draft, draft), /已变化/);
});

test("无效或未知配置不写入，短训练只建议一轮", () => {
  const draft = { values: { epochs: 2, batch_size: 1 } };
  for (const q of ["批量 80", "学习率 -1", "批量 1.5", "更改节点配置", "降低批量", "降低学习率"]) {
    assert.throws(() => proposeConfig(q, draft));
  }
  assert.equal(proposeConfig("短训练配置建议", draft).changes[0].value, 1);
  assert.deepEqual(draft.values, { epochs: 2, batch_size: 1 });
});

test("助手的空闲卡数不把模拟 GPU 计入真实 GPU", () => {
  const result = describeQuery({tool:"resources", observed_at:"today", total:2, rows: [
    { mock:false, idle_gpu:1, gpu:2 }, { mock:true, idle_gpu:4, gpu:8 },
  ]});
  assert.match(result.text, /真实空闲 GPU 1 \/ 2/);
  assert.match(result.text, /模拟 GPU 4 \/ 8/);
});


test("实验助手本地可分派数据、模型、评估、服务和实验向导", () => {
  const questions = [
    ["完整实验怎么做", "workflow"], ["有哪些数据集", "datasets"], ["最近三个模型版本", "models"],
    ["查看评估和混淆矩阵", "evaluations"], ["查询推理服务", "services"],
  ];
  for (const [question, tool] of questions) assert.equal(planQuestion(question).tool, tool);
  assert.deepEqual(allowedExperimentSteps(["datasets.read", "training.read"]).map(x => x.path),
    ["/datasets", "/runs", "/evaluation"]);
  const summary = describeQuery({ tool:"datasets", rows: [{ id:"ds", version_id:"v", training_ready:true }], total:1 });
  const row = summary.rows[0];
  assert.deepEqual(experimentRowLinks(row, ["training.write"]).map(x => x.path), ["/datasets/ds"]);
  assert.deepEqual(experimentRowLinks(row, ["training.write", "models.read", "datasets.read"]).map(x => x.path),
    ["/datasets/ds", "/train/new?dataset_version=v"]);
  assert.equal(experimentRowLinks({ id:"svc", kind:"service", status:"ready" }, [])[0].path, "/runs/svc");
});

test("助手从真实完成任务生成下游草稿，评估数据由操作者选择", async () => {
  const { workflowDialog, saveWorkflow } = await import("../live/workflows.js");
  const job = { kind:"train", status:"succeeded", mock:false, output_model_version_id:"m", dataset_version_id:"d", device_kind:"cpu" };
  const models = [{ id:"m", status:"available", task_type:"text_classification", name:"模型", version:"v1" }];
  const datasets = [{ id:"d", name:"训练集", number:1, task_type:"text_classification" }];
  const options = { models, datasets };
  const item = downstreamDraft("evaluate", job, options, ["training.write"]);
  assert.equal(item.model_version_id, "m");
  assert.equal(item.dataset_version_id, "");
  assert.equal(downstreamDraft("evaluate", {...job, mock:true}, options, ["training.write"]), null);
  assert.equal(downstreamDraft("service", job, options, ["training.write"]), null);
  assert.equal(downstreamDraft("service", job, { models:[] }, ["services.write"]), null);
  const modal = { kind:"job-new", workspaceId:"space", item };
  const dialog = workflowDialog(modal, { data:{ options } });
  assert.match(dialog.fields, /选择独立的评估数据版本/);
  assert.match(dialog.fields, /name="submit_now"\s*\/>/);
  const calls = [];
  const form = new FormData(); form.set("model_version_id", "m"); form.set("dataset_version_id", "held-out");
  const destination = await saveWorkflow({ async request(path, request) {
    calls.push([path, request.method]); return { data:{ id:"new" } };
  } }, modal, form, {});
  assert.deepEqual(calls, [["/workspaces/space/jobs", "POST"]]);
  assert.equal(destination.destination, "/runs/new");
});


test("完整助手页深链经过固定登录回跳，邀请仍优先，外部地址不被接受", () => {
  assert.equal(agentLoginPath(agentPage), "/login?next=training-assistant");
  assert.equal(authLandingPath(null, "/login?next=training-assistant"), agentPage);
  assert.equal(authLandingPath("invite", "/login?next=training-assistant"), "/space");
  assert.equal(authLandingPath(null, "/login?next=https://example.org"), "/home");
  assert.equal(assistantReturnPath("#/runs/one?tab=logs"), "/runs/one?tab=logs");
  for (const path of [agentPage, "//example.org", "/\\example.org", "/login?next=training-assistant", "/join?code=x"])
    assert.equal(assistantReturnPath(path), "/home");
});

test("完整页与浮窗共用同一工作空间实例，无权限或空间时不给助手", () => {
  assert.equal(assistantView(agentPage, false, false, []), "login");
  assert.equal(assistantView(agentPage, true, false, ["assistants.use"]), "no-workspace");
  assert.equal(assistantView(agentPage, true, true, []), "forbidden");
  assert.equal(assistantView(agentPage, true, true, ["assistants.use"]), "full");
  assert.equal(assistantView("/runs", true, true, ["assistants.use"]), "panel");
  const app = readFileSync(new URL("../web/src/App.vue", import.meta.url), "utf8");
  assert.equal((app.match(/<TrainingAgent\s/g) || []).length, 1);
  assert.match(app, /:key="\[ctx.session.user.id, ctx.workspace.id, .*ctx.access.actions/);
  assert.match(app, /:full-page="ctx.path === agentPage"/);
  const view = readFileSync(new URL("../web/src/components/TrainingAgent.vue", import.meta.url), "utf8");
  assert.match(view, /完整页面/);
  assert.match(view, /返回浮窗/);
  assert.match(view, /training-agent--page/);
});

test("助手用固定意图准备业务入口，不将角色写操作或删除交给模型", () => {
  const routes = {
    "查看本空间成员": "members", "查看用户状态": "users", "我有哪些权限？": "permissions",
    "打开工作空间": "workspace", "打开权限管理": "manage_members", "空间管理": "manage_workspace",
    "打开 Hugging Face 导入": "hf_import", "打开 HF 页面": "hf_import",
    "打开本地导入": "local_import", "打开数据处理": "data_process", "预览提交": "reviewSubmission",
  };
  for (const [text, tool] of Object.entries(routes)) assert.equal(planQuestion(text).tool, tool);
  for (const text of ["删除一个用户", "执行命令", "直接提交", "创建用户", "授予角色"])
    assert.equal(planQuestion(text).tool, "blocked");
});
