<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import AdaptiveAgent from "./AdaptiveAgent.vue";
import AssistantModelPicker from "./AssistantModelPicker.vue";
import { api, ctx } from "@/stores/app";
import { errorMessage } from "@/api/client";
import { assistantIntent } from "@live/agent-compose.js";
import { useTrainingAgent } from "@/stores/trainingAgent";
import { experimentRowLinks, toolNames } from "@live/agent-tools.js";
import { DATASET_TASKS } from "@live/components.js";
import { agentPage, assistantReturnPath } from "@live/agent-page.js";

const props = defineProps<{ fullPage?: boolean; concealed?: boolean }>();

const { threads, index, thread, model, connections, settingsError, busy, status, canRepair,
  defaultId, personal, allowPersonal, loadingModels, savingModel, personalError, modelReady, updatePersonal,
  suggestions, send, stop, visit, loadOptions, addThread, removeThread, apply, generate, experimentDrafts, openExperimentDraft,
  approveQuery, permissions, permissionBusy, permissionError, loadPermissions, manageGrant,
  currentDraftJob, review, reviewBusy, reviewError, previewSubmit, finishReview, submissionResult } = useTrainingAgent();
const activeTools = toolNames as Record<string, string>;
const jobNames = {train: "训练", evaluate: "评估", service: "推理服务"} as Record<string, string>;
type HistoryItem = { id: string; goal: string; status: string; created_at: string; engine: "direct" | "legacy" };
const view = ref<"chat" | "settings" | "adaptive">("chat");
const settingsTab = ref<"model" | "permissions">("model");
let settingsReturn: "chat" | "adaptive" = "chat";
const historyOpen = ref(Boolean(props.fullPage && matchMedia("(min-width: 851px)").matches));
const historyRows = ref<HistoryItem[]>([]);
const historyError = ref("");
const linkedRun = ref("");
const adaptiveBusy = ref(false), startError = ref("");
const isBusy = computed(() => busy.value || adaptiveBusy.value);
const currentConnection = computed(() => connections.value.find(row => row.id === model.value));
const workspaceId = ctx.workspace!.id, actorId = ctx.session!.user.id;
const base = "/workspaces/" + encodeURIComponent(workspaceId);
let disposed = false;
const scoped = () => !disposed && workspaceId === ctx.workspace?.id && actorId === ctx.session?.user.id;
let historyRequest: AbortController | undefined;
let startRequest: AbortController | undefined;
let startIdentity: { signature: string; key: string } | undefined;
const historyLabels: Record<string, string> = {
  model: "处理中", tool_approval: "待批准", approval: "待批准", input: "待补充", waiting: "运行中",
   planning: "准备中", runnable: "准备中", failed: "未完成",
  done: "已完成", succeeded: "已完成", cancelled: "已取消",
};
async function refreshHistory() {
  if (!scoped() || !visible() || props.concealed) return;
  historyRequest?.abort();
  const request = historyRequest = new AbortController();
  try {
    const { data } = await api.request<HistoryItem[]>(base + "/adaptive-agents", { signal: request.signal });
    if (request.signal.aborted || !scoped()) return;
    historyRows.value = data.filter(row => row.engine === "direct");
    historyError.value = "";
  } catch (err) {
    if (!request.signal.aborted && scoped()) historyError.value = errorMessage(err);
  }
}
const historyLabel = (value: string) => historyLabels[value] || "处理中";
function closeCompactHistory() {
  if (!props.fullPage || matchMedia("(max-width: 850px)").matches) historyOpen.value = false;
}
function openRecord(id: string) {
  if (isBusy.value || savingModel.value) return;
  linkedRun.value = id;
  view.value = "adaptive";
  closeCompactHistory();
  nextTick(() => panelTitle.value?.focus());
}
function selectLocal(i: number) {
  if (isBusy.value || savingModel.value) return;
  index.value = i;
  view.value = "chat";
  closeCompactHistory();
  nextTick(() => input.value?.focus());
}
function newConversation() {
  if (isBusy.value || savingModel.value) return;
  if ((threads.value[0]?.turns.length || threads.value[0]?.input.trim()) && threads.value.length < 20) addThread();
  selectLocal(0);
  startError.value = "";
}
function chooseModel(id: string) {
  if (!scoped() || isBusy.value || loadingModels.value || savingModel.value || (id && !connections.value.some(row => row.id === id))) return;
  model.value = id;
  startError.value = "";
}
function chooseModelForNewChat(id: string, draft: string) {
  if (!id || !scoped() || isBusy.value || savingModel.value || loadingModels.value ||
      !connections.value.some(row => row.id === id)) return;
  // Keep old drafts and the previous server conversation (including queued messages and approvals).
  const empty = threads.value.findIndex(item => !item.turns.length && !item.input.trim());
  if (empty === -1 && threads.value.length >= 20) return;
  chooseModel(id);
  if (empty === -1) addThread();
  selectLocal(empty === -1 ? 0 : empty);
  thread.value.input = draft;
}
const canOpenFreshDraft = computed(() => threads.value.length < 20 ||
  threads.value.some(item => !item.turns.length && !item.input.trim()));
async function submitPrompt(text: string) {
  const question = text.trim();
  if (!question || !modelReady.value || isBusy.value || ctx.loading || !scoped()) return;
  startError.value = "";
  const connection = currentConnection.value;
  const intent = assistantIntent(question, connection?.id, ctx.access.actions);
  if (intent.kind === "model-required") {
    startError.value = "自主执行需要一个模型。请在输入框选择模型，或在设置中添加连接。";
    if (!thread.value.input.trim()) thread.value.input = question;
    return;
  }
  if (intent.kind === "local" || !connection) {
    await send(question);
    return;
  }
  if (Array.from(question).length > 800) {
    startError.value = "模型执行的目标最多 800 字。请缩短后再发送。";
    return;
  }
  const delivery = { endpoint: connection.endpoint, model: connection.model };
  const signature = JSON.stringify([question, connection.id, intent.allowExperiment, delivery]);
  if (startIdentity?.signature !== signature) startIdentity = { signature, key: Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("") };
  const request = startRequest = new AbortController();
  adaptiveBusy.value = true;
  try {
    const { data } = await api.request<HistoryItem>(base + "/adaptive-agents", { method: "POST", signal: request.signal,
      body: { key: startIdentity.key, goal: question, connection_id: connection.id, allow_experiment: intent.allowExperiment, delivery } });
    if (request.signal.aborted || !scoped()) return;
    if (data.engine !== "direct") throw new Error("当前服务尚未启用直接调用工具，请联系空间管理员。");
    startIdentity = undefined;
    // Do not discard a newer draft written while the request was in flight.
    if (thread.value.input.trim() === question) thread.value.input = "";
    linkedRun.value = data.id;
    view.value = "adaptive";
    closeCompactHistory();
    void refreshHistory();
    nextTick(() => panelTitle.value?.focus());
  } catch (err) { if (scoped() && !request.signal.aborted) startError.value = errorMessage(err); }
  finally { if (startRequest === request) adaptiveBusy.value = false; }
}
const manualTool = ref("");
const confirmManual = ref(false);
const manualMode = ref<"once" | "always">("always");
const manualLimit = ref(5);
const legacyGrantTools = new Set(["workflow_inspect", "workflow_prepare", "planner_observe"]);
const manualOperations = computed(() => permissions.value.operations.filter(item => !legacyGrantTools.has(item.tool)));
const selectedManualTool = computed(() => manualOperations.value.find(item => item.tool === manualTool.value));
const open = ref(Boolean(props.fullPage));
let optionsOpened = false;
const previousPage = ref("/home");
const visible = () => open.value || props.fullPage;
const panelTitle = ref<HTMLElement>();
const removing = ref(false);
function settings(show: boolean) {
  if (show) {
    if (view.value !== "settings") settingsReturn = view.value;
    view.value = "settings";
    settingsTab.value = "model";
    closeCompactHistory();
  } else if (view.value === "settings") view.value = settingsReturn;
  removing.value = false;
  personalError.value = "";
  nextTick(() => (view.value === "chat" ? input.value : panelTitle.value)?.focus());
}
function showPermissions() {
  settingsTab.value = "permissions";
  manualTool.value = "";
  confirmManual.value = false;
  void loadPermissions();
}
function onEscape(event: KeyboardEvent) {
  if (historyOpen.value && (!props.fullPage || matchMedia("(max-width: 850px)").matches)) {
    historyOpen.value = false;
    return;
  }
  if (savingModel.value || isBusy.value) return;
  if (view.value === "settings") settings(false);
  else if (view.value !== "chat") selectLocal(index.value);
  else if (!props.fullPage) toggle();
  else return;
  event.stopPropagation();
}
async function confirmManualGrant() {
  const option = selectedManualTool.value;
  if (option && confirmManual.value) {
    const bound = manualMode.value === "once" && option.risk !== "workflow" ? manualLimit.value : option.limit;
    if (Number.isInteger(bound) && bound >= 1 && bound <= option.limit) await manageGrant(option, undefined, manualMode.value, bound);
  }
  confirmManual.value = false;
}
async function saveModel(event?: Event) {
  if (await updatePersonal(event?.currentTarget as HTMLFormElement | undefined)) settings(false);
}
function manage(path: string) {
  settings(false);
  visit(path);
  if (!props.fullPage) toggle();
}
const feed = ref<HTMLElement>();
const reviewPanel = ref<HTMLElement>();
watch(review, async (pending) => {
  if (!pending) return;
  await nextTick();
  reviewPanel.value?.focus();
  reviewPanel.value?.scrollIntoView({ block: 'nearest' });
}, { flush: 'post' });
const input = ref<HTMLTextAreaElement>();
const launcher = ref<HTMLButtonElement>();
const taskName = (kind: string) => (DATASET_TASKS as Record<string, string>)[kind] || kind;
const clock = (time: string) => new Date(time).toLocaleString("zh-CN", { hour12: false });
function expand() {
  if (savingModel.value || ctx.loading || isBusy.value) return;
  previousPage.value = assistantReturnPath(location.hash);
  visit(agentPage);
}
function returnPanel() {
  if (savingModel.value || ctx.loading || isBusy.value) return;
  open.value = true;
  visit(previousPage.value);
}
function toggle() {
  if (savingModel.value || isBusy.value) return;
  if (props.fullPage) return returnPanel();
  open.value = !open.value;
  if (open.value) { optionsOpened = true; void loadOptions(); void refreshHistory(); }
  else historyOpen.value = false;
  nextTick(() => (open.value ? input.value : launcher.value)?.focus());
}
function go(path: string) {
  if (busy.value || ctx.loading) return;
  visit(path);
  if (matchMedia("(max-width: 1179px)").matches) {
    open.value = false;
    if (!props.fullPage) historyOpen.value = false;
  }
}
function draft(kind: string) {
  if (openExperimentDraft(kind)) toggle();
}
function enter(event: KeyboardEvent) {
  if (!event.isComposing && !event.shiftKey) {
    event.preventDefault();
    void submitPrompt(thread.value.input);
  }
}
watch([() => props.fullPage, () => props.concealed], ([full, concealed]) => {
  if (!full || concealed) return;
  open.value = true;
  if (!optionsOpened) { optionsOpened = true; void loadOptions(); }
  historyOpen.value = matchMedia("(min-width: 851px)").matches;
  void refreshHistory();
  nextTick(() => (view.value === "chat" ? input.value : panelTitle.value)?.focus());
}, { immediate: true });
const onVisible = () => { if (!document.hidden) void refreshHistory(); };
document.addEventListener("visibilitychange", onVisible);
const historyTimer = setInterval(onVisible, 9000);
onBeforeUnmount(() => {
  disposed = true;
  clearInterval(historyTimer);
  historyRequest?.abort();
  startRequest?.abort();
  document.removeEventListener("visibilitychange", onVisible);
});
watch([open, index, status, () => props.fullPage, () => thread.value.turns.length], () => {
  if (feed.value) feed.value.scrollTop = feed.value.scrollHeight;
}, { flush: "post" });
</script>

<template>
  <button v-if="!visible() && !concealed" ref="launcher" class="agent-launch" aria-label="打开训练助手" @click="toggle">
    <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
      <path d="M4 3.5h16a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H10L5 22v-3.5H4a2 2 0 0 1-2-2v-11a2 2 0 0 1 2-2Z"/>
      <path d="M6 11h3l2-4 2 8 2-4h3" stroke-linejoin="round"/>
    </svg>训练助手
  </button>
  <aside v-else-if="!concealed && visible()" class="training-agent" :class="{ 'training-agent--page': fullPage }"
    aria-label="训练助手" @keydown.esc="onEscape">
    <header class="assistant-header">
      <div class="toolbar">
        <button class="icon-control history-button" type="button" aria-label="显示或隐藏会话" title="会话"
          :aria-expanded="historyOpen" aria-controls="assistant-history" @click="historyOpen = !historyOpen; if (historyOpen) refreshHistory()">
          <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M9 5v14"/></svg>
        </button>
        <strong>训练助手</strong>
      </div>
      <div class="toolbar">
        <button class="icon-control" type="button" aria-label="训练助手设置" title="设置" :disabled="isBusy || savingModel"
          :aria-expanded="view === 'settings'" @click="settings(view !== 'settings')">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 7h14M5 12h14M5 17h14"/><path d="M8 5v4m8 1v4m-5 1v4"/></svg>
        </button>
        <button v-if="fullPage" class="icon-control view-toggle" type="button" aria-label="返回浮窗" title="返回浮窗"
          :disabled="isBusy || ctx.loading || savingModel" @click="returnPanel">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 10h6V4m10 10h-6v6M4 20l6-6m10-10-6 6"/></svg>
        </button>
        <button v-else class="icon-control view-toggle" type="button" aria-label="在完整页面打开训练助手" title="在完整页面打开"
          :disabled="isBusy || ctx.loading || savingModel" @click="expand">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4H4v5m11-5h5v5m-5 11h5v-5M4 15v5h5"/></svg>
        </button>
        <button v-if="!fullPage" class="icon-control" type="button" aria-label="关闭训练助手" title="关闭"
          :disabled="isBusy || savingModel" @click="toggle">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>
        </button>
      </div>
    </header>
    <div class="assistant-layout" :class="{ 'history-visible': historyOpen }">
      <nav v-show="historyOpen" id="assistant-history" aria-label="训练助手会话" class="session-list">
        <button class="new-chat" type="button" :disabled="isBusy || savingModel" @click="newConversation">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg> 新对话
        </button>
        <p v-if="threads.some(t => t.turns.length || t.input.trim())" class="session-caption">本地对话 · 本次页面</p>
        <template v-for="(item, i) in threads" :key="item.title + i">
        <div v-if="item.turns.length || item.input.trim()" class="session-entry">
          <button class="session-link" type="button" :title="item.title" :disabled="isBusy || savingModel"
            :aria-current="view === 'chat' && index === i ? 'true' : undefined" @click="selectLocal(i)">{{ item.turns.length ? item.title : '未发送对话' }}</button>
          <button v-if="view === 'chat' && index === i && item.turns.length" class="icon-control delete-local" type="button"
            :disabled="isBusy" aria-label="移除当前本地对话" title="移除当前本地对话" @click="removeThread">×</button>
        </div>
        </template>
        <p class="session-caption">最近活动</p>
        <p v-if="historyError" role="status" class="history-note">未能加载会话。<button class="quiet" type="button" @click="refreshHistory">重试</button></p>
        <p v-else-if="!historyRows.length" class="history-note">暂无会话记录</p>
        <button v-for="item in historyRows" :key="item.id" class="session-link history-link" type="button"
          :disabled="isBusy || savingModel" :title="item.goal"
          :aria-current="view === 'adaptive' && linkedRun === item.id ? 'true' : undefined"
          @click="openRecord(item.id)">
          <span>{{ item.goal }}</span><small>{{ historyLabel(item.status) }}</small>
        </button>
      </nav>
      <div class="assistant-conversation">
        <div v-if="view === 'settings'" class="panel-heading">
          <button class="icon-control" type="button" aria-label="返回对话" title="返回对话" :disabled="savingModel"
            @click="settings(false)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 6-6 6 6 6"/></svg>
          </button>
          <h2 ref="panelTitle" tabindex="-1">设置</h2>
        </div>
        <AdaptiveAgent v-if="view === 'adaptive'" :key="linkedRun" :initial-run="linkedRun"
          :model-options="connections" :models-loading="loadingModels"
          :model-switch-disabled="savingModel || !canOpenFreshDraft"
          @new-model="chooseModelForNewChat" @changed="refreshHistory" />
        <nav v-if="view === 'settings'" class="settings-tabs" aria-label="训练助手设置分类">
          <button type="button" :disabled="savingModel" :aria-pressed="settingsTab === 'model'" @click="settingsTab = 'model'">模型</button>
          <button type="button" :disabled="savingModel" :aria-pressed="settingsTab === 'permissions'" @click="showPermissions">授权</button>
        </nav>
        <section v-if="view === 'settings' && settingsTab === 'permissions'" class="feed settings">
      <h2>助手授权 · {{ ctx.workspace?.name }}</h2>
      <p>仅适用于你在本空间的助手。你的业务权限失效时，助手也会被拒绝。</p>
      <p v-if="permissionBusy" role="status">正在读取授权…</p>
      <p v-if="permissionError" role="alert" class="danger">{{ permissionError }}</p>
      <div v-for="grant in permissions.grants" :key="grant.id" class="consent-line">
        <div><b>{{ permissions.operations.find(item => item.tool === grant.tool)?.label || activeTools[grant.tool] || "任务提交" }}</b>
          <p>{{ grant.target || "当前工作空间" }} · {{ grant.expires_at ? "到期 " + clock(grant.expires_at) : "永久（可随时撤销）" }}</p></div>
        <button class="quiet danger" :disabled="permissionBusy" @click="manageGrant(undefined, grant.id)">撤销</button>
      </div>
      <p v-if="!permissionBusy && !permissions.grants.length">目前没有生效的授权。</p>
      <hr>
      <label for="assistant-grant-tool">手动授权</label>
      <select id="assistant-grant-tool" v-model="manualTool" class="select" :disabled="permissionBusy" @change="confirmManual = false">
        <option value="">请选择一个操作</option>
        <option v-for="operation in manualOperations" :key="operation.tool" :value="operation.tool">{{ operation.label }}</option>
      </select>
      <label for="assistant-grant-mode">授权方式</label>
      <select id="assistant-grant-mode" v-model="manualMode" class="select" :disabled="permissionBusy" @change="confirmManual = false">
        <option value="once">仅下一次（10 分钟内）</option>
        <option value="always">永久允许（可撤销）</option>
      </select>
      <label v-if="manualMode === 'once' && selectedManualTool && selectedManualTool.risk !== 'workflow'">
        查询条数（一次授权只匹配此数量）
        <input v-model.number="manualLimit" type="number" :max="selectedManualTool.limit" min="1" @change="confirmManual = false" />
      </label>
      <p v-if="confirmManual">仅限本空间和当前账号。外发、发布与任务提交仍须按具体内容确认。</p>
      <div class="line">
        <button v-if="confirmManual" class="action" :disabled="permissionBusy" @click="confirmManualGrant">{{ manualMode === "always" ? "确认永久允许" : "确认仅授权下一次" }}</button>
        <button v-else class="action" :disabled="!manualTool || permissionBusy" @click="confirmManual = true">继续授权</button>
        <button v-if="confirmManual" class="quiet" @click="confirmManual = false">取消</button>
      </div>
    </section>
    <section v-else-if="view === 'settings'" class="feed settings">
      <label for="workspace-assistant-model">当前模型</label>
      <select id="workspace-assistant-model" v-model="model" :disabled="isBusy || loadingModels || savingModel">
        <option value="">本地工具（不外发）</option>
        <option v-for="c in connections" :key="c.id" :value="c.id">{{ c.id === defaultId ? "默认 · " : "" }}{{ c.name }} · {{ c.model }}</option>
      </select>
      <p v-if="settingsError" class="danger" role="alert">{{ settingsError }}</p>
      <h2>空间默认模型</h2>
      <p v-if="defaultId">{{ connections.find(c => c.id === defaultId)?.name }} · {{ connections.find(c => c.id === defaultId)?.model }}</p>
      <p v-else>尚未配置。请管理员添加文本连接，并在空间授权中选择默认模型。</p>
      <div class="line">
        <button v-if="defaultId" class="action" @click="model = defaultId; settings(false)">使用默认模型</button>
        <button v-if="ctx.access.actions.includes('settings.manage')" class="quiet" @click="manage('/admin/settings')">平台连接 ↗</button>
        <button v-if="ctx.access.actions.includes('members.manage')" class="quiet" @click="manage('/assistants')">空间授权 ↗</button>
      </div>
      <hr/>
      <h2>我的模型</h2>
      <p v-if="!allowPersonal">此空间暂未开放个人模型，请联系空间管理员。</p>
      <p v-else>支持 OpenAI 兼容的云端接口。密钥保存在平台服务端，仅供你在本空间使用。费用由你的服务商收取。</p>
      <form v-if="allowPersonal" autocomplete="off" @submit.prevent.stop="saveModel">
        <label>API 基础地址
          <input type="url" name="endpoint" required maxlength="1000" placeholder="https://api.example.com/v1" :value="personal.endpoint" />
        </label>
        <small>使用公网 HTTPS，平台会追加 /chat/completions</small>
        <label>模型名称<input name="model" required maxlength="200" :value="personal.model" placeholder="填写服务商提供的模型 ID" /></label>
        <label>API 密钥<input type="password" name="secret" required maxlength="512" autocomplete="new-password"
          :placeholder="personal.id ? '已配置，修改时需重新输入' : '输入 API Key'" /></label>
        <div class="line">
          <button class="action" type="submit" :disabled="savingModel || removing">{{ savingModel ? "处理中…" : "保存并使用" }}</button>
          <button v-if="personal.id" type="button" :disabled="savingModel" @click="model = personal.id; settings(false)">使用已保存的模型</button>
        </div>
      </form>
      <div v-if="personal.id" class="remove">
        <button v-if="!removing" class="danger" :disabled="savingModel" @click="removing = true">移除个人连接</button>
        <template v-else>
          <p>将删除此连接的密钥，保留历史请求记录。</p>
          <button :disabled="savingModel" @click="removing = false">取消</button>
          <button class="danger" :disabled="savingModel" @click="saveModel()">确认移除</button>
        </template>
      </div>
      <p v-if="personalError" class="danger" role="alert">{{ personalError }}</p>
    </section>
    <div v-else-if="view === 'chat'" ref="feed" class="feed" aria-live="polite">
      <button v-if="currentDraftJob" class="action" :disabled="reviewBusy || busy" @click="previewSubmit(currentDraftJob)">预览提交当前草稿</button>
      <section v-if="review" ref="reviewPanel" class="result consent-card" aria-label="任务提交预览" tabindex="-1">
        <strong>确认提交{{ jobNames[review.kind] }} · {{ review.name }}</strong>
        <p>草稿修订 {{ review.revision }} · {{ review.mock ? "模拟训练" : "真实任务" }} · {{ review.device_kind === "cuda" ? review.gpu_count + " 张 GPU" : "CPU" }}</p>
        <p>模型：{{ review.model }}<template v-if="review.dataset"> · 数据：{{ review.dataset }}</template></p>
        <p v-if="review.device_id">指定设备：{{ review.device_id }}</p>
        <p v-if="review.kind === 'train'">轮数 {{ review.config.epochs }} · Batch size {{ review.config.batch_size }} · 学习率 {{ review.config.learning_rate }}</p>
        <p>只同意这一次；提交到正常调度队列，可能消耗计算资源。</p>
        <div class="experiment-actions">
          <button class="action" :disabled="reviewBusy || busy" @click="finishReview(true)">确认提交一次</button>
          <button class="quiet" :disabled="reviewBusy || busy" @click="finishReview(false)">取消并撤销</button>
        </div>
      </section>
      <p v-if="reviewError" class="danger" role="alert">{{ reviewError }}</p>
      <p v-if="submissionResult" role="status">已提交：{{ jobNames[submissionResult.kind] }}
        <button class="quiet" @click="go('/runs/' + encodeURIComponent(submissionResult.id))">查看状态 ↗</button>
      </p>
      <div v-if="experimentDrafts.length" class="experiment-actions" aria-label="从当前训练产物继续">
        <button v-for="option in experimentDrafts" :key="option.kind" type="button" class="quiet" :disabled="busy" @click="draft(option.kind)">
          {{ option.kind === "evaluate" ? "预填评估草稿" : "预填服务草稿" }}
        </button>
      </div>
      <section v-if="!thread.turns.length" class="welcome">
        <h2>你想做什么实验？</h2>
        <p>查数据、选模型，或描述你想跑的实验。</p>
        <div class="welcome-prompts">
          <button class="prompt" type="button" :disabled="isBusy || ctx.loading || loadingModels"
            @click="submitPrompt('帮我跑一次完整实验，从训练到独立评估')">跑一次完整实验</button>
          <button class="prompt" v-for="q in suggestions.filter(s => s !== '打开实验向导').slice(0, 2)" :key="q"
            type="button" :disabled="isBusy || ctx.loading || loadingModels" @click="submitPrompt(q)">{{ q }}</button>
        </div>
      </section>
      <article v-for="(turn, i) in thread.turns" :key="i">
        <p class="question">{{ turn.question }}</p>
        <p v-if="turn.text" class="answer">{{ turn.text }}</p>
        <section v-if="turn.consent" class="result consent-card" aria-label="助手权限请求">
          <b>需要你的同意：{{ turn.consent.operation.label }}</b>
          <p>范围：{{ ctx.workspace?.name }}<template v-if="turn.consent.query.job_id"> · 任务 {{ turn.consent.query.job_id }}</template>。
            <template v-if="turn.consent.operation.risk === 'navigate'">只打开平台表单，不执行变更。</template>
            <template v-else>本次至多读取 {{ turn.consent.query.limit }} 条，不发给模型。</template></p>
          <div class="experiment-actions">
            <button class="action" :disabled="busy" @click="approveQuery(turn, 'once')">仅同意这一次</button>
            <button class="quiet" :disabled="busy" @click="approveQuery(turn, 'always')">在本空间永久允许（最多 10 条）</button>
            <button class="quiet" :disabled="busy" @click="turn.consent = undefined; turn.text = '未授权，未执行。';">不同意</button>
          </div>
        </section>
        <dl v-if="turn.localRows?.length" class="result local-results">
          <template v-for="(row, i) in turn.localRows" :key="i"><dt>{{ row.label }}</dt><dd>{{ row.value }}</dd></template>
        </dl>
        <section class="result" v-for="(row, n) in turn.rows" :key="n">
          <div class="line">
            <strong>{{ n + 1 }}. {{ row.name }}</strong>
            <span :class="{ danger: row.status === 'failed' }">{{ row.asset ? row.version : row.id ? row.state : row.accepting ? "接收任务" : "暂不接收" }}</span>
          </div>
          <p v-if="row.asset" class="meta">
            {{ taskName(row.task_type) }}<template v-if="row.asset === 'datasets'"> · {{ row.samples }} 条</template>
            <template v-if="row.asset === 'models' && row.available"> · 可用于评估和服务</template>
          </p>
          <template v-else-if="row.id">
            <div class="meta">{{ clock(row.created_at) }} · {{ row.mock ? '模拟 · ' + row.gpu_count + ' 张卡' : row.device_kind === 'cuda' ? 'GPU' : 'CPU' }}</div>
            <template v-if="row.diagnosis">
              <b>{{ row.diagnosis.label }}</b> · {{ row.diagnosis.code || "未上报错误码" }}
              <p>{{ row.diagnosis.advice }}</p>
              <p class="delta" v-if="row.diagnosis.batch">Batch size　{{ row.config.batch_size }} → {{ row.diagnosis.batch }}</p>
            </template>
            <p v-if="row.queue_reason">{{ row.queue_reason }}</p>
            <p v-if="row.metrics?.accuracy != null">准确率 {{ (row.metrics.accuracy * 100).toFixed(1) }}%</p>
            <p v-if="row.metrics?.macro_f1 != null">Macro F1 {{ row.metrics.macro_f1.toFixed(3) }}</p>
            <p v-if="row.metrics?.loss != null">Loss {{ row.metrics.loss.toFixed(3) }}</p>
          </template>
          <p v-else>{{ row.mock ? "模拟 GPU" : "真实 GPU" }} 空闲 {{ row.idle_gpu }} / {{ row.gpu }} 张<span v-if="!row.mock"> · CPU {{ row.cpu }} 个</span></p>
          <div v-if="row.id" class="experiment-actions">
            <button v-for="link in experimentRowLinks(row, ctx.access.actions)" :key="link.path + link.label" class="quiet" @click="go(link.path)">{{ link.label }}</button>
            <button v-if="row.status === 'draft' && ctx.access.actions.includes(row.kind === 'service' ? 'services.write' : 'training.write')"
              class="quiet" :disabled="busy || reviewBusy" @click="previewSubmit(row.id)">预览提交此草稿</button>
            <button v-if="row.diagnosis?.batch && canRepair" class="action" @click="go('/train/new?copy=' + encodeURIComponent(row.id) + '&repair=oom')">预览配置副本</button>
          </div>
        </section>
        <button v-if="turn.link === '/train/new' && ctx.path === '/train/new'" class="action"
          :disabled="busy || ctx.loading" @click="generate(turn)">按当前表单生成建议</button>
        <button v-else-if="turn.link" class="action" @click="go(turn.link)">{{ turn.caption }}</button>
        <section v-if="turn.proposal" class="result">
          <p v-for="change in turn.proposal.changes" :key="change.field">{{ change.label }}　{{ change.before }} → {{ change.value }}</p>
          <button v-if="!turn.applied && !turn.error" class="action" :disabled="busy || ctx.loading" @click="apply(turn)">确认填入表单</button>
          <b v-if="turn.applied">已应用</b>
        </section>
        <p v-if="turn.error" role="alert" class="danger">{{ turn.error }}</p>
        <button v-if="turn.error && !busy" class="quiet" @click="submitPrompt(turn.question)">重新提问</button>
      </article>
      <div v-if="busy" class="line" role="status">{{ status }}… <button v-if="status !== '正在取消'" class="quiet" @click="stop()">停止</button></div>
    </div>
        <footer v-if="view === 'chat'">
          <p v-if="startError" class="danger" role="alert">{{ startError }}</p>
          <form class="composer" @submit.prevent="submitPrompt(thread.input)">
            <textarea v-model="thread.input" ref="input" rows="2" maxlength="1200" aria-label="向训练助手提问"
              placeholder="描述你想做的事" @keydown.enter="enter" />
            <div class="line">
              <AssistantModelPicker :connections="connections" :model="model" :loading="loadingModels"
                :disabled="isBusy || savingModel" @choose="chooseModel" />
              <span v-if="adaptiveBusy" class="hint" role="status">正在准备会话…</span>
              <button class="action send-button" type="submit" aria-label="发送" title="发送"
                :disabled="!modelReady || isBusy || !thread.input.trim() || ctx.loading">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5m-6 6 6-6 6 6"/></svg>
              </button>
            </div>
          </form>
        </footer>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.agent-launch,.training-agent { position:fixed; z-index:55; right:0; font-size:14px; }
.agent-launch { display:flex; align-items:center; gap:8px; right:22px; bottom:78px; padding:11px 15px; color:white;
  background:#202a3b; box-shadow:0 7px 24px #14213625; border:0; border-radius:18px; }
.agent-launch:hover { background:#30425f; }
.training-agent { --agent-surface:#fff; --agent-muted:#556274; --agent-line:#e5eaf0; --agent-tint:#f4f6f9; --agent-accent:#4d5264;
  top:50px; bottom:0; width:min(424px,100vw); display:flex; flex-direction:column; background:var(--agent-surface);
  color:#182131; border:1px solid var(--agent-line); box-shadow:-8px 6px 32px #20314a17; line-height:1.6; overflow-wrap:anywhere; }
.training-agent--page { position:relative; inset:auto; width:100%; z-index:auto; min-height:460px;
  height:calc(100dvh - 116px); border-radius:16px; box-shadow:none; overflow:hidden; }
.training-agent button { background:none; border:0; padding:6px 9px; color:var(--agent-accent); border-radius:8px; }
.training-agent button:hover:not(:disabled) { background:#f0f0f4; }
.training-agent button:disabled { opacity:.56; cursor:default; }
.training-agent button:focus-visible,.training-agent summary:focus-visible { outline:2px solid var(--agent-accent); outline-offset:2px; }
.training-agent .action { color:white; background:#27272e; padding:5px 11px; font-size:12px; font-weight:650; }
.training-agent .action:hover:not(:disabled) { background:#484851; }
.assistant-header,.toolbar,.line { display:flex; align-items:center; gap:8px; }
.assistant-header { min-height:52px; justify-content:space-between; padding:7px 14px; border-bottom:1px solid var(--agent-line); }
.assistant-header strong { white-space:nowrap; font-size:15px; font-weight:650; }
.training-agent .icon-control { display:inline-grid; place-items:center; flex:none; width:36px; height:36px; padding:0; color:var(--agent-muted); }
.training-agent .icon-control[aria-expanded="true"] { background:#efeff3; color:#383b47; }
.training-agent svg { width:18px; height:18px; fill:none; stroke:currentColor; stroke-width:1.7; stroke-linecap:round; stroke-linejoin:round; }
.assistant-layout { display:grid; grid-template-columns:minmax(0,1fr); grid-template-rows:minmax(0,1fr); flex:1; min-height:0; }
.training-agent--page .assistant-layout.history-visible { grid-template-columns:minmax(180px,224px) minmax(0,1fr); }
.assistant-conversation { display:flex; flex-direction:column; min-width:0; min-height:0; }
.assistant-conversation > * { width:min(100%, 790px); align-self:center; box-sizing:border-box; }
.assistant-conversation > .adaptive { width:100%; }
.session-list { min-width:0; min-height:0; overflow:auto; overscroll-behavior:contain; border-right:1px solid var(--agent-line);
  background:#f8f8fa; padding:12px 10px; }
.training-agent .new-chat { display:flex; align-items:center; gap:7px; padding:8px 10px; margin-bottom:18px; width:100%;
  color:#263955; border:1px solid #dfe5ed; background:white; text-align:left; font-weight:620; }
.session-caption { margin:13px 8px 4px; color:var(--agent-muted); font-size:12px; font-weight:640; }
.session-entry { display:flex; min-width:0; align-items:center; }
.training-agent .session-link { display:block; width:100%; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
  text-align:left; color:#29374a; padding:7px 9px; min-height:36px; }
.training-agent .session-link[aria-current="true"] { background:#ebebf0; color:#272831; }
.history-link span { display:block; overflow:hidden; text-overflow:ellipsis; }
.session-link small,.history-note { color:var(--agent-muted); font-size:12px; }
.history-note { margin:1px 8px 8px; }
.panel-heading { display:flex; gap:6px; align-items:center; padding:7px 16px; }
.panel-heading h2 { margin:0; font-size:16px; font-weight:680; }
.panel-heading h2:focus { outline:none; }
.settings-tabs { display:flex; gap:5px; padding:0 20px 8px; }
.settings-tabs button { min-width:72px; }
.settings-tabs button[aria-pressed="true"] { color:#243653; background:#e9eff8; font-weight:660; }
.feed { flex:1; min-height:0; padding:16px 22px; overflow:auto; overscroll-behavior:contain; }
.settings h2 { font-size:17px; margin-top:12px; }
.settings p { margin:6px 0 12px; color:var(--agent-muted); }
.settings hr { margin:18px 0; border:0; border-top:1px solid var(--agent-line); }
.settings label { display:block; margin:10px 0 4px; font-weight:540; }
.settings input,.settings select { display:block; color:inherit; background:white; width:100%; min-width:0; font:inherit; font-weight:400;
  margin-top:4px; padding:8px 10px; border:1px solid #c9d1d7; border-radius:8px; }
.settings small { color:var(--agent-muted); font-size:13px; }
.settings .line { flex-wrap:wrap; justify-content:flex-start; }
.settings form .line,.remove { margin-top:14px; }
.welcome { padding-block:clamp(15px,13vh,142px) 14px; }
.welcome h2 { margin:0 0 5px; color:#192333; font-size:clamp(25px,3.4vw,42px); line-height:1.15; letter-spacing:-.035em; font-weight:650; }
.welcome p,.meta,.hint { color:var(--agent-muted); }
.welcome-prompts { display:flex; gap:7px; flex-wrap:wrap; margin-top:18px; }
.welcome .prompt { padding:7px 10px; color:#31415c; border:1px solid #dde5f0; background:#fbfcfe; }
article { margin-bottom:22px; }
.question,.answer { white-space:pre-wrap; margin-bottom:12px; }
.question { background:#f1f1f5; width:fit-content; max-width:92%; margin-left:auto; padding:9px 14px; border-radius:14px 14px 3px 14px; }
details { color:var(--agent-muted); margin:9px 0; }
summary { cursor:pointer; color:var(--agent-accent); }
.result { padding:14px; border:1px solid var(--agent-line); border-radius:10px; margin:10px 0; }
.result p { margin:6px 0; }
.meta { margin:3px 0 9px; }
.consent-card { border-color:#9cb4d8; background:#f5f8fd; }
.consent-line { display:flex; align-items:flex-start; justify-content:space-between; padding:8px 0; border-bottom:1px solid var(--agent-line); }
.local-results { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:5px 10px; }
.local-results dd { margin:0; }
.delta { color:#284884; font-weight:600; }
.experiment-actions { display:flex; flex-wrap:wrap; gap:5px 7px; margin:6px 0 4px; }
.training-agent .danger { color:#aa263a; }
.training-agent footer { padding:8px 20px 14px; }
.composer { width:100%; background:white; border:1px solid #dce3ed; padding:9px 10px 6px; border-radius:15px; min-width:0;
  box-shadow:0 3px 18px #283f6110; }
.composer:focus-within { border-color:#809cc8; }
.composer textarea { background:transparent; width:100%; min-width:0; padding:4px 5px; border:0; color:inherit; outline:0;
  resize:vertical; min-height:52px; max-height:130px; }
.composer .line { justify-content:space-between; min-width:0; }
.training-agent .send-button { padding:0; width:34px; height:34px; display:grid; place-items:center; flex:none; margin-left:auto; }
.training-agent:not(.training-agent--page) .assistant-layout.history-visible { grid-template-rows:auto minmax(0,1fr); }
.training-agent:not(.training-agent--page) .session-list { max-height:39dvh; border-right:0; border-bottom:1px solid var(--agent-line); }
@media (min-width:1180px) {
  :global(.main-area:has(.training-agent:not(.training-agent--page))) { margin-right:424px; }
}
@media (min-width:1180px) and (max-width:1439px) {
  :global(.content:has(.training-agent:not(.training-agent--page)) [data-form="training-wizard"] .live-field-grid) {
    grid-template-columns:repeat(auto-fit,minmax(min(250px,100%),1fr));
  }
}
@media (max-width:850px) {
  .training-agent--page .assistant-layout.history-visible { grid-template-columns:minmax(0,1fr); grid-template-rows:auto minmax(0,1fr); }
  .training-agent--page .session-list { max-height:37dvh; border-right:0; border-bottom:1px solid var(--agent-line); }
}
@media (max-width:480px) {
  .training-agent--page { min-height:430px; height:calc(100dvh - 105px); border-radius:12px; }
  .feed { padding:12px; }
  .agent-launch { right:12px; bottom:84px; }
  .assistant-header,.training-agent footer { padding:7px 11px; }
  .training-agent .icon-control,.training-agent .send-button { min-height:40px; min-width:40px; }
  .welcome { padding-top:30px; }
}
</style>
