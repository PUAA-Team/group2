<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import AgentWorkflow from "./AgentWorkflow.vue";
import AdaptiveAgent from "./AdaptiveAgent.vue";
import { ctx } from "@/stores/app";
import { useTrainingAgent } from "@/stores/trainingAgent";
import { experimentRowLinks, toolNames } from "@live/agent-tools.js";
import { DATASET_TASKS } from "@live/components.js";
import { agentPage, assistantReturnPath } from "@live/agent-page.js";

const props = defineProps<{ fullPage?: boolean; concealed?: boolean }>();

const { threads, index, thread, model, connections, settingsError, busy, status, canRepair,
  defaultId, personal, allowPersonal, loadingModels, savingModel, personalError, modelReady, updatePersonal,
  suggestions, send, stop, visit, loadOptions, addThread, removeThread, apply, generate, experimentDrafts, openExperimentDraft,
  approveQuery, previewModel, declineModel, approveModel, permissions, permissionBusy, permissionError, loadPermissions, manageGrant,
  currentDraftJob, review, reviewBusy, reviewError, previewSubmit, finishReview, submissionResult } = useTrainingAgent();
const activeTools = toolNames as Record<string, string>;
const jobNames = {train: "训练", evaluate: "评估", service: "推理服务"} as Record<string, string>;
const collapseKind = ref<"model" | "permissions" | "workflow" | "adaptive" | "">("");
const workflowGoal = ref("");
const adaptiveGoal = ref("");
const linkedWorkflow = ref("");
function showAdaptive(goal = "") {
  collapseKind.value = collapseKind.value === "adaptive" && !goal ? "" : "adaptive";
  adaptiveGoal.value = goal;
  menu.value = false;
}
function openLinkedWorkflow(id?: string) {
  linkedWorkflow.value = id || "";
  workflowGoal.value = "";
  collapseKind.value = "workflow";
  menu.value = false;
}
function showWorkflow(goal = "") {
  collapseKind.value = collapseKind.value === "workflow" && !goal ? "" : "workflow";
  workflowGoal.value = goal;
  linkedWorkflow.value = "";
  menu.value = false;
}
const manualTool = ref("");
const confirmManual = ref(false);
const manualMode = ref<"once" | "always">("always");
const manualLimit = ref(5);
const selectedManualTool = computed(() => permissions.value.operations.find(item => item.tool === manualTool.value));
const open = ref(Boolean(props.fullPage));
let optionsOpened = false;
const previousPage = ref("/home");
const visible = () => open.value || props.fullPage;
const menu = ref(false);
const configuring = computed(() => collapseKind.value === "model");
const removing = ref(false);
function settings(show: boolean) {
  collapseKind.value = show ? "model" : "";
  menu.value = removing.value = false;
  personalError.value = "";
}
function showPermissions() {
  collapseKind.value = collapseKind.value === "permissions" ? "" : "permissions";
  menu.value = false;
  manualTool.value = "";
  confirmManual.value = false;
  if (collapseKind.value === "permissions") void loadPermissions();
}
async function confirmManualGrant() {
  const option = permissions.value.operations.find(item => item.tool === manualTool.value);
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
  if (savingModel.value || ctx.loading) return;
  previousPage.value = assistantReturnPath(location.hash);
  visit(agentPage);
}
function returnPanel() {
  if (savingModel.value || ctx.loading || busy.value) return;
  open.value = true;
  visit(previousPage.value);
}
function toggle() {
  if (savingModel.value) return;
  if (props.fullPage) return returnPanel();
  open.value = !open.value;
  settings(false);
  if (open.value) { optionsOpened = true; void loadOptions(); }
  nextTick(() => (open.value ? input.value : launcher.value)?.focus());
}
function go(path: string) {
  if (busy.value || ctx.loading) return;
  visit(path);
  if (matchMedia("(max-width: 1179px)").matches) {
    open.value = false;
    if (!props.fullPage) settings(false);
  }
}
function draft(kind: string) {
  if (openExperimentDraft(kind)) toggle();
}
function enter(event: KeyboardEvent) {
  if (!event.isComposing && !event.shiftKey) {
    event.preventDefault();
    void send(thread.value.input);
  }
}
watch([() => props.fullPage, () => props.concealed], ([full, concealed]) => {
  if (!full || concealed) return;
  open.value = true;
  if (!optionsOpened) { optionsOpened = true; void loadOptions(); }
  nextTick(() => input.value?.focus());
}, { immediate: true });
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
    aria-label="训练助手" @keydown.esc.stop="toggle">
    <header>
      <strong>训练助手</strong>
      <span class="space">{{ ctx.workspace?.name }}</span>
      <button class="quiet" :disabled="busy || loadingModels || savingModel" @click="settings(!configuring)" :aria-expanded="configuring">{{ configuring ? "返回对话" : "模型设置" }}</button>
      <button class="quiet" :disabled="busy || savingModel || reviewBusy" @click="showPermissions" :aria-expanded="collapseKind === 'permissions'">{{ collapseKind === 'permissions' ? "返回对话" : "授权管理" }}</button>
      <button class="quiet" :disabled="busy || savingModel || reviewBusy" :aria-expanded="collapseKind === 'workflow'" @click="showWorkflow()">{{ collapseKind === 'workflow' ? "返回对话" : "实验工作流" }}</button>
      <button class="quiet" :disabled="busy || savingModel || reviewBusy" :aria-expanded="collapseKind === 'adaptive'" @click="showAdaptive()">{{ collapseKind === 'adaptive' ? "返回对话" : "智能执行" }}</button>
      <button v-if="!collapseKind" class="quiet" :disabled="busy" @click="menu = !menu" :aria-expanded="menu">会话</button>
      <button v-if="!collapseKind" class="quiet" :disabled="busy || threads.length >= 20" @click="addThread(); menu = false" title="新建对话（最多 20 个）">＋ 新建</button>
      <button v-if="fullPage" class="quiet view-toggle" :disabled="busy || ctx.loading" @click="returnPanel">返回浮窗</button>
      <button v-else class="quiet view-toggle" :disabled="ctx.loading || busy" @click="expand">完整页面 ↗</button>
      <button v-if="!fullPage" class="close" aria-label="关闭训练助手" @click="toggle">×</button>
    </header>
    <div v-if="menu" class="threads">
      <select v-model="index" aria-label="切换对话" :disabled="busy">
        <option v-for="(t, i) in threads" :key="i" :value="i">{{ i + 1 }} · {{ t.title }}</option>
      </select>
      <div class="line">
        <input v-model="thread.title" maxlength="32" aria-label="重命名对话" />
        <button class="quiet" :disabled="busy" @click="removeThread()">删除对话</button>
      </div>
      <span>仅保留在当前页面，刷新后清空。模型请求记录单独保存。</span>
    </div>
    <AdaptiveAgent v-if="collapseKind === 'adaptive'" :goal="adaptiveGoal" :choices="connections" :preferred="model"
      @setup="settings(true)" @workflow="openLinkedWorkflow" />
    <AgentWorkflow v-else-if="collapseKind === 'workflow'" :goal="workflowGoal" :initial-flow="linkedWorkflow" />
    <section v-else-if="collapseKind === 'permissions'" class="feed settings">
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
        <option v-for="operation in permissions.operations" :key="operation.tool" :value="operation.tool">{{ operation.label }}</option>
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
    <section v-else-if="configuring" class="feed settings">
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
    <div v-else ref="feed" class="feed" aria-live="polite">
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
      <section v-if="!modelReady && !loadingModels" class="setup">
        <h2>连接云端模型</h2>
        <p>尚无可用的默认模型。{{ allowPersonal ? "可配置个人 API" : "请联系空间管理员" }}，也可以使用本地工具查询任务。</p>
        <button class="action" @click="settings(true)">配置模型</button>
        <button class="quiet" @click="model = ''">使用本地工具</button>
      </section>
      <section v-else-if="!thread.turns.length && !loadingModels" class="welcome">
        <div class="emblem" aria-hidden="true">
          <svg width="30" height="30" viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M4 25V6M4 25H29M8 18l5-6 5 4 9-10M21 6h6v6" stroke-linejoin="round" stroke-linecap="round"/>
          </svg>
        </div>
        <h2>从哪一步开始实验？</h2>
        <p>查找数据和模型，配置训练，再查看评估和推理。涉及资源的任务由你提交。</p>
        <button class="prompt" v-for="q in suggestions" :key="q" :disabled="busy || ctx.loading" @click="send(q)">
          {{ q }} <span aria-hidden="true">↗</span>
        </button>
      </section>
      <article v-for="(turn, i) in thread.turns" :key="i">
        <p class="question">{{ turn.question }}</p>
        <p v-if="turn.answer" class="answer"><b>模型回复</b> · {{ turn.answer }}</p>
        <details v-if="turn.trace">
          <summary>{{ turn.trace.name }} · 已查询 {{ turn.trace.count }} / {{ turn.trace.total }} 项</summary>
          {{ turn.trace.scope }}<br/>{{ clock(turn.trace.time) }}
        </details>
        <p v-if="turn.text" class="answer">{{ turn.text }}</p>
        <div v-if="turn.steps" class="experiment-actions">
          <button class="action" :disabled="busy" @click="showAdaptive(turn.question)">用智能体执行</button>
          <button class="quiet" :disabled="busy" @click="showWorkflow(turn.question)">计划并执行实验</button>
        </div>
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
        <section v-if="turn.modelOffer" class="result consent-card" aria-label="模型外发确认">
          <b>{{ turn.modelOffer.name }} · {{ turn.modelOffer.model }}</b>
          <template v-if="turn.modelPreview">
            <p>服务地址：{{ turn.modelPreview.preview.connection.endpoint }} · 输出上限 {{ turn.modelPreview.preview.max_tokens }} Token</p>
            <p v-if="Object.keys(turn.modelPreview.preview.redactions || {}).length">
              {{ Object.entries(turn.modelPreview.preview.redactions || {}).map(([k, n]) => k + '已脱敏 ' + n).join('、') }}
            </p>
            <pre class="external-preview">{{ turn.modelPreview.preview.text }}</pre>
            <details><summary>附带的系统指令</summary><pre class="external-preview">{{ turn.modelPreview.preview.system }}</pre></details>
          </template>
          <p v-else>本地预览不调用模型。实际外发只包含本轮脱敏提问和系统指令，可能计费。</p>
          <div class="experiment-actions">
            <button v-if="turn.modelPreview" class="action" :disabled="busy" @click="approveModel(turn)">确认发送这一次</button>
            <button v-else class="action" :disabled="busy" @click="previewModel(turn)">查看外发预览</button>
            <button class="quiet" :disabled="busy" @click="declineModel(turn)">不发送</button>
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
        <nav v-if="turn.steps?.length" class="experiment-actions" aria-label="实验步骤">
          <button v-for="step in turn.steps" :key="step.path" class="quiet" @click="go(step.path)">{{ step.label }} ↗</button>
        </nav>
        <button v-if="turn.link === '/train/new' && ctx.path === '/train/new'" class="action"
          :disabled="busy || ctx.loading" @click="generate(turn)">按当前表单生成建议</button>
        <button v-else-if="turn.link" class="action" @click="go(turn.link)">{{ turn.caption }}</button>
        <section v-if="turn.proposal" class="result">
          <p v-for="change in turn.proposal.changes" :key="change.field">{{ change.label }}　{{ change.before }} → {{ change.value }}</p>
          <button v-if="!turn.applied && !turn.error" class="action" :disabled="busy || ctx.loading" @click="apply(turn)">确认填入表单</button>
          <b v-if="turn.applied">已应用</b>
        </section>
        <button v-if="turn.requestId" class="quiet" @click="go('/assistants/' + turn.requestId)">查看模型请求</button>
        <p v-if="turn.error" role="alert" class="danger">{{ turn.error }}</p>
        <button v-if="turn.error && !busy" class="quiet" @click="send(turn.question)">重新提问</button>
      </article>
      <div v-if="busy" class="line" role="status">{{ status }}… <button v-if="status !== '正在取消'" class="quiet" @click="stop()">停止</button></div>
    </div>
    <footer v-if="!collapseKind">
      <div v-if="thread.turns.length && modelReady && !busy" class="shortcuts">
        <button v-for="q in suggestions.slice(0, 2)" :key="q" @click="send(q)">{{ q }}</button>
      </div>
      <div class="composer">
        <textarea v-model="thread.input" ref="input" rows="2" maxlength="1200" aria-label="向训练助手提问"
          placeholder="输入问题，Shift + Enter 换行" @keydown.enter="enter" />
        <div class="line">
          <select v-model="model" :disabled="busy || loadingModels" aria-label="选择助手模式">
            <option v-if="!defaultId" value="default" disabled>{{ loadingModels ? "读取模型中…" : "默认模型 · 未配置" }}</option>
            <option v-for="c in connections" :key="c.id" :value="c.id">{{ c.id === defaultId ? '默认 · ' : '' }}{{ c.name }} · {{ c.model }}</option>
            <option value="">本地工具 · 不外发</option>
          </select>
          <button class="action" :disabled="!modelReady || busy || !thread.input.trim() || ctx.loading" @click="send(thread.input)">发送</button>
        </div>
      </div>
      <div v-if="model && modelReady" class="hint">本地工具不外发；使用外部模型前会单独询问。</div>
      <div v-if="settingsError" class="danger">{{ settingsError }}</div>
    </footer>
  </aside>
</template>

<style scoped>
.external-preview { white-space:pre-wrap; overflow-wrap:anywhere; }
.agent-launch,.training-agent { position:fixed; z-index:55; right:0; font-size:14px; }
.agent-launch { right:22px; bottom:78px; background:var(--blue); color:white; box-shadow:0 4px 14px #173f362a; padding:12px 16px; border:0; border-radius:22px; display:flex; gap:8px; align-items:center; }
.training-agent { top:50px; bottom:0; width:min(438px,100vw); display:flex; flex-direction:column; background:white; border-left:1px solid var(--line); box-shadow:-8px 6px 30px #1b334014; line-height:1.65; overflow-wrap:anywhere; }
.training-agent--page { position:relative; top:auto; bottom:auto; right:auto; width:100%; z-index:auto;
  min-height:440px; height:calc(100dvh - 121px); border:1px solid var(--line); border-radius:8px; box-shadow:none; }
.training-agent--page .feed, .training-agent--page footer { width:min(100%, 840px); align-self:center; }
.training-agent button { background:none; border:none; color:var(--blue); padding:5px 7px; border-radius:6px; flex-shrink:0; }
.training-agent button:hover { background:var(--blue-light); }
.training-agent button:disabled { opacity:.52; cursor:default; }
.training-agent .action { color:#fff; background:var(--blue); padding:6px 13px; }
.training-agent .action:hover,.agent-launch:hover { background:var(--blue-dark); }
.training-agent header,.line,.shortcuts { display:flex; align-items:center; gap:8px; }
.training-agent header { padding:13px 14px 13px 20px; border-bottom:1px solid var(--line); gap:4px; flex-wrap:wrap; }
.view-toggle { white-space:nowrap; }
.training-agent header strong { font-size:16px; flex-shrink:0; }
.training-agent .close { font-size:23px; line-height:1; color:var(--muted); }
.space { flex:1; text-overflow:ellipsis; white-space:nowrap; overflow:hidden; margin-left:6px; color:var(--muted); }
.line { justify-content:space-between; }
.line span { flex-shrink:0; color:var(--muted); }
.feed { flex:1; min-height:0; padding:20px; overflow-y:auto; overscroll-behavior:contain; }
.setup { background:var(--blue-light); padding:20px; border-radius:12px; margin-top:20px; }
.setup h2,.settings h2 { font-size:17px; }
.setup p,.settings p { margin:6px 0 12px; color:var(--muted); }
.settings hr { margin:18px 0; border:0; border-top:1px solid var(--line); }
.settings label { display:block; margin:10px 0 4px; font-weight:500; }
.settings input { display:block; width:100%; font:inherit; font-weight:400; margin-top:4px; padding:8px 10px; border:1px solid #c9d1d7; border-radius:6px; }
.settings small { color:var(--muted); font-size:14px; }
.settings .line { flex-wrap:wrap; justify-content:flex-start; }
.settings form .line,.remove { margin-top:14px; }
.setup .quiet { margin-left:8px; }
.welcome { padding-top:clamp(8px,6vh,60px); }
.emblem { width:52px; height:52px; display:grid; place-items:center; border-radius:14px; color:var(--blue); background:var(--blue-light); margin-bottom:18px; }
.welcome h2 { font-size:21px; margin-bottom:8px; }
.welcome p,.meta,.hint,.threads { color:var(--muted); }
.welcome .prompt { display:flex; width:100%; align-items:center; justify-content:space-between; border:1px solid var(--line); margin-top:10px; padding:12px 14px; color:var(--ink); text-align:left; }
.prompt span { color:var(--blue); font-size:17px; }
article { margin-bottom:22px; }
.question,.answer { white-space:pre-wrap; margin-bottom:12px; }
.question { background:var(--blue-light); width:fit-content; max-width:92%; margin-left:auto; padding:9px 14px; border-radius:12px 12px 2px 12px; }
details { color:var(--muted); margin:9px 0; }
summary { cursor:pointer; color:var(--blue); }
.result { padding:14px; border:1px solid var(--line); border-radius:8px; margin:10px 0; }
.result p { margin:6px 0; }
.meta { margin:3px 0 9px; }
.consent-card { border-color:var(--blue); background:var(--bg); }
.consent-line { display:flex; align-items:center; justify-content:space-between; padding:8px 0; border-bottom:1px solid var(--line); }
.local-results { display:grid; grid-template-columns:minmax(0, 1fr) auto; gap:5px 10px; }
.local-results dd { margin:0; }
.delta { color:var(--blue-dark); font-weight:600; }
.experiment-actions { display:flex; flex-wrap:wrap; gap:5px 7px; margin:6px 0 4px; }
.training-agent .danger { color:var(--red); }
.threads { display:grid; gap:8px; padding:12px 18px; background:var(--bg); }
.threads input,.threads select,.composer { padding:9px; border:1px solid #c9d1d7; border-radius:8px; min-width:0; width:100%; background:white; }
.training-agent footer { padding:10px 16px 15px; }
.composer:focus-within { border-color:var(--blue); }
.composer textarea,.composer select { background:white; width:100%; border:none; color:var(--ink); resize:vertical; max-height:130px; }
.composer textarea { outline:none; }
.composer select { width:auto; max-width:70%; color:var(--muted); }
.shortcuts { overflow-x:auto; margin-bottom:8px; }
.shortcuts button { white-space:nowrap; background:var(--bg); }
@media (min-width:1180px) {
  :global(.main-area:has(.training-agent)) { margin-right:438px; }
}
@media (min-width:1180px) and (max-width:1439px) {
  :global(.content:has(.training-agent) [data-form="training-wizard"] .live-field-grid) {
    grid-template-columns:repeat(auto-fit, minmax(min(250px,100%),1fr));
  }
}
@media (max-width:480px) {
  .feed { padding:14px; }
  .agent-launch { right:12px; bottom:84px; }
  .training-agent header { padding:10px; }
  .training-agent footer { padding:8px 12px; }
  .space { display:none; }
  header strong { margin-right:auto; }
}
</style>
