import { computed, onBeforeUnmount, reactive, ref } from "vue";
import { api, ctx, navigate, openModal, triggerRender } from "@/stores/app";
import { errorMessage } from "@/api/client";
import { sendAgentQuestion, applyConfig, describeQuery, planQuestion, proposeConfig, toolNames, allowedExperimentSteps, downstreamDraft } from "@live/agent-tools.js";
import { captureDraft } from "@live/training-wizard.js";

type Turn = {
  question: string; text?: string; error?: string; answer?: string; rows?: any[]; trace?: any;
  requestId?: string; proposal?: ReturnType<typeof proposeConfig>; applied?: boolean;
  link?: string; caption?: string; steps?: ReturnType<typeof allowedExperimentSteps>;
};
type Thread = { title: string; turns: Turn[]; input: string };
type Personal = { id?: string; model?: string; endpoint?: string; revision: number };
const newThread = (): Thread => ({ title: "新对话", turns: [], input: "" });

export function useTrainingAgent() {
  const workspace = ctx.workspace!.id;
  const base = "/workspaces/" + workspace;
  const requests = base + "/assistant-requests";
  const threads = ref<Thread[]>([newThread()]);
  const index = ref(0);
  const thread = computed(() => threads.value[index.value]);
  const connections = ref<{ id: string; name: string; model: string; endpoint: string }[]>([]);
  const model = ref("default");
  const defaultId = ref("");
  const personal = ref<Personal>({ revision: 0 });
  const allowPersonal = ref(false);
  const loadingModels = ref(false);
  const savingModel = ref(false);
  const personalError = ref("");
  const modelReady = computed(() => !loadingModels.value);
  const status = ref("");
  const settingsError = ref("");
  const busy = computed(() => Boolean(status.value));
  const writable = computed(() => ctx.access.actions.includes("training.write"));
  const currentJob = computed(() => ctx.data.item?.kind === "train" && ctx.path.startsWith("/runs/") ? ctx.data.item.id : "");
  const canRepair = computed(() => writable.value && ["models.read", "datasets.read"].every(k => ctx.access.actions.includes(k)));
  const suggestions = computed(() => [
    ...(currentJob.value ? ["诊断当前任务"] : []),
    ...(ctx.path === "/train/new" ? ["给我一份短训练配置建议"] : []),
    "打开实验向导", ...(ctx.access.actions.includes("datasets.read") ? ["有哪些可用数据集？"] : []),
    ...(ctx.access.actions.includes("models.read") ? ["有哪些模型版本？"] : []),
    "分析最近 5 个失败任务", "还有多少空闲 GPU？",
  ]);
  let controller: AbortController | null = null;
  let optionsRequest: AbortController | null = null;
  let running: Turn | null = null;
  const drafts = new WeakMap<Turn, object>();

  function addThread() {
    if (busy.value || threads.value.length >= 20) return;
    threads.value.unshift(newThread());
    index.value = 0;
  }

  function removeThread() {
    if (busy.value) return;
    threads.value.splice(index.value, 1);
    if (!threads.value.length) threads.value.push(newThread());
    index.value = 0;
  }

  async function loadOptions() {
    optionsRequest?.abort();
    const request = optionsRequest = new AbortController();
    loadingModels.value = true;
    try {
      const { data } = await api.request(base + "/assistant-options", { signal: request.signal });
      if (request.signal.aborted) return;
      const policy = data.policy;
      const enabled = policy.enabled && policy.scopes.includes("agent");
      const usingDefault = model.value === "default" || !!defaultId.value && model.value === defaultId.value;
      defaultId.value = data.agent_default_id || "";
      personal.value = data.personal_agent;
      allowPersonal.value = enabled && policy.allow_personal_agent;
      connections.value = enabled
        ? data.connections.filter((c: any) => policy.connection_ids.includes(c.id) && c.capabilities.includes("text")) : [];
      const own = allowPersonal.value && personal.value.id;
      if (own) connections.value.push({ id: own, name: "个人模型", model: personal.value.model!, endpoint: personal.value.endpoint! });
      if (usingDefault || (model.value && !connections.value.some(c => c.id === model.value)))
        model.value = defaultId.value || own || "";
      settingsError.value = "";
    } catch (err) {
      if (request.signal.aborted) return;
      connections.value = []; defaultId.value = ""; allowPersonal.value = false;
      model.value = "";
      settingsError.value = errorMessage(err);
    } finally {
      if (!request.signal.aborted) loadingModels.value = false;
    }
  }

  async function updatePersonal(form?: HTMLFormElement) {
    if (savingModel.value || loadingModels.value || busy.value) return false;
    savingModel.value = true;
    personalError.value = "";
    try {
      const revision = personal.value.revision;
      if (form) {
        const fields = new FormData(form);
        const endpoint = String(fields.get("endpoint")).trim().replace(/\/+$/, "");
        if (!endpoint.startsWith("https://") || /\/chat\/completions$/i.test(endpoint))
          throw new Error("请填写 HTTPS 基础地址，不含 /chat/completions。");
        const { data } = await api.request(base + "/personal-agent", { method: "POST", body: {
          revision, endpoint, model: fields.get("model"), secret: fields.get("secret"),
        } });
        model.value = data.id;
      } else {
        await api.request(base + "/personal-agent/remove", { method: "POST", revision });
        if (model.value === personal.value.id) model.value = "default";
      }
      await loadOptions();
      return true;
    } catch (err) {
      personalError.value = errorMessage(err);
      return false;
    } finally { savingModel.value = false; }
  }

  // 仅在当前向导上操作。表单中尚未离开焦点的字段也要参与过期判断。
  function currentDraft() {
    if (ctx.workspace?.id !== workspace || ctx.path !== "/train/new" || ctx.loading || !writable.value ||
        ctx.wizard?.workspaceId !== workspace) return null;
    const form = document.querySelector<HTMLFormElement>('[data-form="training-wizard"]');
    if (!form) return null;
    return captureDraft(ctx.wizard, new FormData(form));
  }

  function configure(turn: Turn) {
    if (!writable.value) throw new Error("当前账号没有训练写入权限。");
    const draft = currentDraft();
    if (!draft) {
      turn.text = "请先打开训练向导，再按当前表单生成建议。";
      turn.link = "/train/new"; turn.caption = "打开训练向导";
      return;
    }
    turn.proposal = proposeConfig(turn.question, draft);
    turn.link = undefined;
    drafts.set(turn, draft);
    turn.text = "核对后可填入当前向导。只修改表单，不保存或提交。";
  }

  function generate(turn: Turn) {
    turn.error = undefined;
    try { configure(turn); }
    catch (err) { turn.error = errorMessage(err); }
  }

  function apply(turn: Turn) {
    try {
      if (!turn.proposal || turn.applied) return;
      applyConfig(turn.proposal, drafts.get(turn), currentDraft());
      turn.applied = true;
      turn.text = "已填入向导，请在参数与资源步骤核对。";
      triggerRender();
    } catch (err) { turn.error = errorMessage(err); }
  }

  async function runTool(turn: Turn, signal: AbortSignal, override?: string) {
    const previous = thread.value.turns.slice(0, -1).reverse().find(row => row.rows?.[0]?.kind === "train")?.rows ?? [];
    const local = planQuestion(turn.question, previous, currentJob.value);
    const tool = override || local.tool;
    if (tool === "none") return;
    if (tool === "workflow") {
      turn.steps = allowedExperimentSteps(ctx.access.actions);
      turn.text = "按数据、模型、训练、评估和推理顺序完成实验。助手只打开页面或草稿，不会自动导入、提交训练或发布服务。";
      return;
    }
    if (tool === "configure") return configure(turn);
    if (tool === "blocked") { turn.text = "助手不能提交、重跑或停止任务。你可以先查看任务，再自行决定。"; return; }
    if (tool === "unknownJob" || tool === "detail" && !(local.job_id || currentJob.value)) { turn.text = "找不到对应任务，请先查最近的训练，再指定第几项。"; return; }
    if (tool === "annotation") {
      turn.text = "打开标注批次，选择智能标注，核对样本和预览。采纳后仍需复核。";
      turn.link = "/annotation"; turn.caption = "打开在线标注"; return;
    }
    if (tool === "logs") {
      turn.text = "在训练任务的日志页选择智能解释。确认前请检查脱敏内容。";
      turn.link = currentJob.value ? "/runs/" + currentJob.value + "?tab=logs" : "/runs";
      turn.caption = currentJob.value ? "查看日志" : "查看训练任务"; return;
    }
    if (!Object.hasOwn(toolNames, tool)) {
      turn.text = "可以查询本空间的数据和模型、本人训练和评估、推理服务、训练设备，也可以打开实验向导或在训练向导生成参数建议。";
      return;
    }
    status.value = "正在查询工作空间";
    const { data } = await api.request(base + "/agent-tools", { method: "POST", signal,
      body: { tool, limit: local.limit ?? 5, ...(tool === "detail" ? { job_id: local.job_id || currentJob.value } : {}) } });
    if (signal.aborted) return;
    Object.assign(turn, describeQuery(data));
    if (tool === "resources") { turn.link = "/monitor"; turn.caption = "查看资源监控"; }
  }

  async function execute(turn: Turn, task: (signal: AbortSignal) => Promise<void>) {
    if (busy.value) return;
    const request = controller = new AbortController();
    running = turn;
    status.value = "正在准备";
    try { await task(request.signal); }
    catch (err) { if (!request.signal.aborted) turn.error = errorMessage(err); }
    finally {
      if (controller === request) { status.value = ""; controller = null; running = null; }
    }
  }

  async function send(text: string) {
    const question = text.trim();
    if (!question || !modelReady.value || busy.value || ctx.loading || ctx.workspace?.id !== workspace) return;
    if (thread.value.title === "新对话") thread.value.title = question.slice(0, 22);
    thread.value.input = "";
    const turn = reactive<Turn>({ question });
    thread.value.turns.push(turn);
    await execute(turn, async signal => {
      const earlier = thread.value.turns.slice(0, -1).reverse().find(row => row.rows?.[0]?.kind === "train")?.rows;
      // 结构化业务查询留在平台；只有无法在本地解答的文本才发给所选模型。
      if (!model.value || planQuestion(question, earlier, currentJob.value).tool !== "help")
        return runTool(turn, signal);
      const selected = connections.value.find(connection => connection.id === model.value);
      if (!selected) throw new Error("请重新选择模型。");
      status.value = "正在发送";
      await sendAgentQuestion(api, requests, selected, turn, signal);
      if (signal.aborted) return;
      const path = requests + "/" + turn.requestId;
      status.value = "等待模型处理";
      for (let i = 0; i < 45; i++) {
        await new Promise(resolve => setTimeout(resolve, 1000));
        if (signal.aborted) return;
        const { data } = await api.request(path, { signal });
        if (signal.aborted) return;
        if (data.status === "succeeded") {
          turn.answer = data.result.answer;
          return runTool(turn, signal, data.result.tool);
        }
        if (!["queued", "running"].includes(data.status)) throw new Error(data.error?.message || "本次调用已结束，请查看请求记录。");
      }
      turn.text = "模型尚未返回，请查看请求记录。不要重复发送。";
    });
  }

  async function stop() {
    const turn = running;
    if (!turn) return;
    controller?.abort();
    controller = null; running = null;
    turn.text = "已停止。";
    status.value = "";
    if (turn.requestId && !turn.answer) {
      status.value = "正在取消";
      try {
        await api.request(requests + "/" + turn.requestId + "/cancel", { method: "POST" });
        turn.text = "请求已取消。已发出的调用仍可能产生费用。";
      } catch (err) { turn.error = errorMessage(err); }
      finally { status.value = ""; }
    }
  }

  const experimentDrafts = computed(() => {
    const job = ctx.path.startsWith("/runs/") && !ctx.loading && ctx.workspace?.id === workspace ? ctx.data.item : null;
    return (["evaluate", "service"] as const).flatMap(kind => {
      const item = downstreamDraft(kind, job, ctx.data.options, ctx.access.actions);
      return item ? [{ kind, item }] : [];
    });
  });

  function openExperimentDraft(kind: string) {
    if (busy.value || ctx.ui.modal) return false;
    const option = experimentDrafts.value.find(row => row.kind === kind);
    if (!option) return false;
    openModal("job-new", option.item);
    return true;
  }

  function visit(path: string) {
    if (ctx.workspace?.id !== workspace || ctx.loading || busy.value) return;
    navigate(path);
  }

  onBeforeUnmount(() => { controller?.abort(); optionsRequest?.abort(); });
  return { threads, index, thread, model, connections, settingsError, busy, status, writable, canRepair, suggestions,
    defaultId, personal, allowPersonal, loadingModels, savingModel, personalError, modelReady, updatePersonal,
    send, stop, visit, loadOptions, addThread, removeThread, apply, generate, experimentDrafts, openExperimentDraft };
}
