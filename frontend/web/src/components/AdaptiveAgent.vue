<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { api, ctx, navigate } from "@/stores/app";
import { errorMessage } from "@/api/client";
import AgentResultCard, { type AgentCard } from "./AgentResultCard.vue";
import AssistantModelPicker from "./AssistantModelPicker.vue";

type Connection = { id: string; name: string; model: string; endpoint: string };
const props = defineProps<{ initialRun: string; legacyArchive?: boolean;
  modelOptions?: Connection[]; modelsLoading?: boolean; modelSwitchDisabled?: boolean }>();
const emit = defineEmits<{ changed: []; newModel: [id: string, draft: string] }>();
const scope = ctx.workspace!.id;
const path = "/workspaces/" + encodeURIComponent(scope) + "/adaptive-agents";
const answer = ref(""), busy = ref(false), error = ref("");
const feed = ref<HTMLElement>(), input = ref<HTMLTextAreaElement>();
type ChatMessage = { role: "user" | "assistant"; text: string; key?: string; at?: string };
type Trace = { label: string; tool?: string; value?: Record<string, unknown>; card?: AgentCard; at: string; links?: Array<{ path: string; label: string }> };
type HistoryItem = { sequence: number; kind: "message"; payload: ChatMessage } | { sequence: number; kind: "event"; payload: Trace };
type HistoryPage = { items: HistoryItem[]; before: number | null };
type Timeline = { time: number; key: string; message: ChatMessage } | { time: number; key: string; event: Trace };
type Destination = { endpoint: string; model: string };
type QueuedMessage = { text: string; key: string };
let identity: { text: string; key: string } | undefined;
type State = {
  id: string; goal: string; engine: "direct" | "legacy"; status: string; revision: number;
  messages?: ChatMessage[]; history?: HistoryPage; queued?: QueuedMessage[]; ongoing_delivery?: boolean; model_target?: Destination;
  model_status?: string; preview_stale?: boolean; restricted?: boolean;
  preview?: { request_id: string; digest: string; expires_at: string; details: {
    connection: Connection; text: string; system: string; max_tokens: number } };
  pending?: { tool?: string; nonce?: string; summary?: Record<string, unknown>; message?: string; note?: string;
    question?: string; path?: string; reusable?: boolean; expires?: string; retry_model?: boolean };
  observations?: { observe_job?: Record<string,{ kind: string; status: string; metrics?: Record<string, number>; artifact_ready?: boolean }> };
  trace?: Trace[];
};
const selected = ref<State | null>(null);
const loadingEarlier = ref(false);
const earlier = ref<HistoryItem[]>([]), earlierBefore = ref<number | null | undefined>(undefined);
const before = computed(() => earlierBefore.value === undefined ? selected.value?.history?.before : earlierBefore.value);
const chat = computed<ChatMessage[]>(() => selected.value?.messages || (selected.value ?
  [{ role: "user", text: selected.value.goal }] : []));
const waitingRead = computed(() => selected.value?.engine === "direct" && selected.value.status === "waiting_tool");
const canQueue = computed(() => selected.value && !terminal.has(selected.value.status) && selected.value.status !== "input" && !waitingRead.value);
const canSend = computed(() => selected.value && !selected.value.restricted && (props.legacyArchive ?
  selected.value.status === "input" : Boolean(selected.value.model_target) &&
    (selected.value.ongoing_delivery || waitingRead.value || terminal.has(selected.value.status) || selected.value.status === "input")));
const quietEvents = new Set(["生成逐次外发预览", "收到后续消息", "需要补充条件", "智能体结束"]);
const timeline = computed<Timeline[]>(() => {
  const page = selected.value?.history?.items || [];
  if (selected.value?.restricted) return [];
  if (page.length) {
    const entries = [...new Map([...earlier.value, ...page].map(entry => [entry.sequence, entry])).values()];
    return entries.sort((a, b) => a.sequence - b.sequence).flatMap<Timeline>(entry => entry.kind === "message"
      ? [{ message: entry.payload, key: "record-" + entry.sequence, time: entry.sequence }]
      : quietEvents.has(entry.payload.label) ? [] : [{ event: entry.payload, key: "record-" + entry.sequence, time: entry.sequence }]);
  }
  const events = (selected.value?.trace || []).filter(event => !quietEvents.has(event.label));
  return [
    ...chat.value.map((message, i) => ({ message, key: "msg-" + (message.key || i), time: Date.parse(message.at || "") || 0 })),
    ...events.map((event, i) => ({ event, key: "evt-" + event.at + i, time: Date.parse(event.at) || 0 })),
  ].sort((a, b) => a.time - b.time);
});
type ConversationBlock = { key: string; message: ChatMessage } | { key: string; events: Trace[] } |
  { key: string; card: AgentCard };
const blocks = computed(() => {
  const result: ConversationBlock[] = [];
  for (const entry of timeline.value) {
    if ("message" in entry) result.push({ key: entry.key, message: entry.message });
    else if (entry.event.card) result.push({ key: entry.key, card: entry.event.card });
    else {
      const previous = result.at(-1);
      if (previous && "events" in previous) previous.events.push(entry.event);
      else result.push({ key: entry.key, events: [entry.event] });
    }
  }
  return result;
});
function eventCaption(events: Trace[]) {
  const labels = [...new Set(events.map(entry => entry.tool && tools[entry.tool]).filter(Boolean))];
  const last = events.at(-1)?.label || "处理记录";
  if (last === "等待批准工具" || last === "批准工具") return last + (labels.length ? " · " + labels.at(-1) : "");
  if (labels.length) return labels.length <= 2 ? labels.join(" · ") : labels.slice(0, 2).join(" · ") + " 等操作";
  return last;
}
const labels: Record<string, string> = { planning: "准备中", model: "处理中", tool: "使用工具", tool_approval: "待批准",
  fetching_hf: "读取公开数据文件", waiting_experiment: "等待旧实验结果", waiting_tool: "短暂观察任务，可继续对话", input: "等你回复", done: "可以继续提问", failed: "已停止", cancelled: "已取消" };
const tools: Record<string, string> = { find_data: "查找数据版本", list_datasets: "列出数据集", lookup_data: "按名查数据版本",
  lookup_models: "按名查模型版本", find_models: "查找模型版本", find_resources: "查询资源",
  find_jobs: "查询本人训练", lookup_jobs: "查找本人任务", read_job_result: "读取任务结果",
  compare_job_results: "对比平台结果", platform_info: "查询平台信息", split_data: "划分独立数据",
  clean_data: "清洗数据", augment_data: "增强数据", observe_data: "查看处理结果", publish_data: "保存处理后数据",
  create_train: "创建训练草稿", submit_job: "提交任务", observe_job: "观察任务及产物",
  create_eval: "创建评估草稿", lookup_services: "按名查推理服务", create_service: "创建推理草稿",
  deploy_service: "提交推理部署", observe_service: "查看推理服务状态", invoke_service: "发起内部推理",
  observe_call: "查看推理回执", stop_run: "停止本人任务", update_profile: "修改本人显示名",
  retry_run: "创建重跑草稿", submit_draft: "提交已有草稿", list_training_runs: "列出本人训练与评估",
  list_services: "列出本人推理服务", change_member_role: "修改当前空间普通成员角色",
  find_annotation_sources: "查找标注数据", find_annotation_batches: "查询标注批次", create_annotation: "创建标注批次",
  label_sample: "保存或提交指定标注", review_annotation: "复核指定标注", publish_annotation: "发布标注版本",
  copy_uploaded_dataset: "复制已上传数据版本", import_public_dataset: "导入公开数据文件", invoke_image: "内部图像推理",
  add_workspace_member: "添加已有平台成员", remove_workspace_member: "移除普通空间成员",
  list_workspace_joins: "查询待审核加入申请", review_workspace_join: "审核加入申请",
  create_workspace: "新建工作空间", rename_workspace: "重命名当前空间", finish: "完成", propose_experiment: "旧实验计划", observe_experiment: "读取旧实验结果" };
const displayKey: Record<string, string> = {
  dataset: "数据", dataset_id: "数据集", dataset_version_id: "数据版本", model_id: "模型",
  model_version_id: "模型版本", revision: "修订", job: "任务", job_id: "任务编号",
  device_kind: "设备", config: "参数", epochs: "轮次", batch_size: "批大小", learning_rate: "学习率",
  samples: "样本量", kind: "类型", training: "训练", evaluation: "评估",
};
function localLink(path: unknown): path is string {
  return typeof path === "string" && /^\/(?:runs|datasets|models)\/[a-z]+_[a-z0-9]+(?:\?tab=(?:logs|metrics|versions|artifacts))?$/.test(path);
}
const terminal = new Set(["done", "failed", "cancelled"]);
let interval: ReturnType<typeof setInterval> | undefined, disposed = false;
const onScope = () => !disposed && ctx.workspace?.id === scope;
async function load(id: string) {
  const { data } = await api.request<State>(path + "/" + encodeURIComponent(id));
  if (data.engine !== (props.legacyArchive ? "legacy" : "direct"))
    throw new Error("该记录不属于当前会话列表。");
  return data;
}
async function update(task: () => Promise<void>) {
  if (busy.value || !onScope()) return;
  busy.value = true; error.value = "";
  try { await task(); }
  catch (err) { if (onScope()) error.value = errorMessage(err); }
  finally { busy.value = false; }
}
async function select(id: string) {
  if (!id) return;
  await update(async () => {
    const state = await load(id);
    if (onScope()) { selected.value = state; answer.value = ""; earlier.value = []; earlierBefore.value = undefined; }
  });
}
async function refresh() {
  if (!onScope() || busy.value || document.hidden) return;
  try {
    const id = selected.value?.id;
    if (id && selected.value) {
      const state = await load(id);
      if (onScope() && !busy.value && selected.value?.id === id && state.revision >= selected.value.revision)
        selected.value = state;
    }
  } catch (err) { if (onScope() && !busy.value) error.value = errorMessage(err); }
}
async function act(kind: string, mode?: string) {
  const item = selected.value;
  if (!item) return;
  const body = kind === "model-confirm" ? { request_id: item.preview?.request_id, digest: item.preview?.digest }
    : kind === "decision" ? { nonce: item.pending?.nonce, mode }
      : { revision: item.revision, ...(kind === "resume" ? { answer: answer.value.trim() } : {}) };
  await update(async () => {
    const { data } = await api.request<State>(path + "/" + encodeURIComponent(item.id) + "/" + kind,
                                           { method: "POST", body });
    if (onScope()) { selected.value = data; if (kind === "resume") answer.value = ""; emit("changed"); }
  });
}
function startNewModel(id: string) {
  if (busy.value || !onScope() || props.modelSwitchDisabled || props.modelsLoading ||
      !props.modelOptions?.some(row => row.id === id)) return;
  emit("newModel", id, answer.value);
}
async function submit() {
  const item = selected.value, text = answer.value.trim();
  if (!item || !text || !canSend.value || busy.value) return;
  if (Array.from(text).length > 800) { error.value = "一条消息最多 800 字。"; return; }
  if (props.legacyArchive) return act("resume");
  if (identity?.text !== text) identity = { text, key: Array.from(crypto.getRandomValues(new Uint8Array(16)),
    byte => byte.toString(16).padStart(2, "0")).join("") };
  const key = identity.key;
  await update(async () => {
    const { data } = await api.request<State>(path + "/" + encodeURIComponent(item.id) + "/messages",
      { method: "POST", body: { key, message: text, delivery: item.model_target } });
    if (onScope()) {
      selected.value = data;
      if (answer.value.trim() === text) answer.value = "";
      identity = undefined;
      emit("changed");
      await nextTick();
      if (feed.value) feed.value.scrollTop = feed.value.scrollHeight;
      input.value?.focus();
    }
  });
}
async function loadEarlier() {
  const item = selected.value, cursor = before.value;
  if (!item || !cursor || busy.value) return;
  const scroll = feed.value?.scrollTop || 0, height = feed.value?.scrollHeight || 0;
  await update(async () => {
    loadingEarlier.value = true;
    try {
      const { data } = await api.request<HistoryPage>(path + "/" + encodeURIComponent(item.id) + "/history?before=" + cursor);
      if (onScope()) {
        earlier.value = [...data.items, ...earlier.value];
        earlierBefore.value = data.before;
        await nextTick();
        if (feed.value) feed.value.scrollTop = scroll + feed.value.scrollHeight - height;
      }
    } finally {
      loadingEarlier.value = false;
    }
  });
}
async function removeQueued(key: string) {
  const item = selected.value;
  if (!item) return;
  await update(async () => {
    const { data } = await api.request<State>(path + "/" + encodeURIComponent(item.id) + "/messages/" +
      encodeURIComponent(key), { method: "DELETE" });
    if (onScope()) selected.value = data;
  });
}
function enter(event: KeyboardEvent) {
  if (!event.isComposing && !event.shiftKey) { event.preventDefault(); void submit(); }
}
watch(() => [timeline.value.length, selected.value?.status, !!selected.value?.preview], () => {
  const el = feed.value;
  const keepPosition = el && el.scrollHeight - el.clientHeight - el.scrollTop > 90;
  if (!keepPosition) void nextTick(() => { if (feed.value) feed.value.scrollTop = feed.value.scrollHeight; });
});
function jump(target: string) {
  if (["/datasets/new", "/datasets/new?source=hf", "/models", "/runs", "/monitor",
       "/data-operations", "/space?tab=manage", "/admin/users"].includes(target)) navigate(target);
}
onMounted(() => {
  void select(props.initialRun);
  interval = setInterval(refresh, 1750);
});
onUnmounted(() => { disposed = true; clearInterval(interval); });
</script>

<template>
  <section class="adaptive" aria-label="助手会话">
    <div v-if="selected" class="session-meta">
      <span aria-live="polite">{{ labels[selected.status] || selected.status }}</span>
    </div>
    <div ref="feed" class="chat-feed">
      <p v-if="error" role="alert" class="danger">{{ error }}</p>
      <p v-if="!selected && busy" role="status" class="muted">正在读取会话…</p>
      <button v-if="!selected && error" class="quiet" type="button" @click="select(initialRun)">重试加载</button>
      <article v-if="selected" aria-label="对话内容">
        <div v-if="before && !selected.restricted" class="history-divider">
          <button class="older" type="button" :disabled="busy" :aria-busy="loadingEarlier" @click="loadEarlier">
            <svg v-if="loadingEarlier" class="history-spinner" viewBox="0 0 24 24" aria-hidden="true">
              <path d="M20 12a8 8 0 1 1-8-8"/>
            </svg>
            <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="m7 14 5-5 5 5"/></svg>
            <span aria-live="polite">{{ loadingEarlier ? "正在读取…" : "查看更早消息" }}</span>
          </button>
        </div>
        <div class="messages" aria-live="polite">
          <template v-for="item in blocks" :key="item.key">
            <div v-if="'message' in item" class="message" :class="item.message.role">
              <span v-if="item.message.role === 'assistant'" class="assistant-label">训练助手</span>
              <p>{{ item.message.text }}</p>
            </div>
            <AgentResultCard v-else-if="'card' in item" :card="item.card" />
            <details v-else class="activity-line" aria-label="这一步的调用与授权">
              <summary>{{ eventCaption(item.events) }}</summary>
              <ol><li v-for="(event, index) in item.events" :key="event.at + index">
                <details v-if="event.value || event.links?.length">
                  <summary>{{ event.label }}<template v-if="event.tool"> · {{ tools[event.tool] || event.tool }}</template></summary>
                  <dl v-if="event.value"><template v-for="(value, name) in event.value" :key="name">
                    <dt>{{ displayKey[name] || name }}</dt><dd>{{ typeof value === "object" ? JSON.stringify(value, null, 2) : value }}</dd>
                  </template></dl>
                  <template v-for="link in event.links" :key="link.path">
                    <button v-if="localLink(link.path)" type="button" class="quiet" @click="navigate(link.path)">{{ link.label }} ↗</button>
                  </template>
                </details>
                <span v-else>{{ event.label }}<template v-if="event.tool"> · {{ tools[event.tool] || event.tool }}</template></span>
              </li></ol>
            </details>
          </template>
        </div>
        <p v-if="selected.restricted" role="status" class="muted">业务权限已变化，相关内容不能继续显示或外发。</p>
        <p v-if="selected.preview_stale" role="alert" class="danger">该模型预览已失效，不会发送。可停止后继续提问。</p>
        <div v-if="selected.pending?.message && selected.status === 'failed'" role="alert" class="warning">
          {{ legacyArchive ? selected.pending.message : "已保留进度，可以继续对话。" }}
          <button v-if="selected.pending.retry_model && selected.model_target" class="quiet" type="button"
            :disabled="busy" @click="act('retry-model')">继续执行</button>
        </div>

        <section v-if="legacyArchive && selected.preview" class="review-card" aria-label="本轮模型外发预览">
          <div class="review-title"><b>确认外发</b><span>{{ selected.preview.details.connection.name }} · {{ selected.preview.details.connection.model }}</span></div>
          <p class="endpoint">{{ selected.preview.details.connection.endpoint }}</p>
          <details><summary>查看确切外发内容</summary><pre>{{ selected.preview.details.text }}</pre></details>
          <details><summary>系统指令与输出限制</summary>
            <p>输出上限 {{ selected.preview.details.max_tokens }} Token；到期 {{ new Date(selected.preview.expires_at).toLocaleString() }}。</p>
            <pre>{{ selected.preview.details.system }}</pre></details>
          <div class="actions">
            <button class="primary" type="button" :disabled="busy" @click="act('model-confirm')">确认外发</button>
          </div>
        </section>
        <p v-else-if="selected.preview && !selected.ongoing_delivery" class="warning">
          这是旧版未发送的请求。请先停止，再在此会话继续。
        </p>
        <p v-else-if="selected.status === 'model' && ['queued','running'].includes(selected.model_status || '')" class="muted">
          正在等待模型返回。
        </p>
        <section v-if="selected.status === 'tool_approval' && selected.pending?.nonce" class="review-card" aria-label="智能体工具批准">
          <div class="review-title"><b>批准操作</b><span>{{ tools[selected.pending.tool || ''] || selected.pending.tool }}</span></div>
          <dl><template v-for="(value, name) in selected.pending.summary" :key="name">
            <dt>{{ displayKey[name] || name }}</dt><dd>{{ typeof value === "object" ? JSON.stringify(value, null, 2) : value }}</dd>
          </template></dl>
          <div class="actions">
            <button class="primary" type="button" :disabled="busy" @click="act('decision','once')">同意一次</button>
            <button v-if="selected.pending.reusable" class="quiet" type="button" :disabled="busy" @click="act('decision','always')">本空间永久允许</button>
            <button class="quiet" type="button" :disabled="busy" @click="act('decision','deny')">拒绝</button>
          </div>
        </section>
        <template v-if="selected.status === 'input' && !selected.restricted">
          <p v-if="selected.pending?.question && chat.at(-1)?.text !== selected.pending.question" class="assistant-fallback">{{ selected.pending.question }}</p>
          <button v-if="selected.pending?.path" type="button" class="quiet" @click="jump(selected.pending.path)">打开建议页面 ↗</button>
        </template>
        <p v-if="selected.pending?.note && selected.status === 'done' && chat.at(-1)?.text !== selected.pending.note"
          class="assistant-fallback">{{ selected.pending.note }}</p>
      </article>
    </div>
    <footer v-if="selected" class="chat-controls">
      <ul v-if="selected.queued?.length" class="queued" aria-label="待处理追加">
        <li v-for="message in selected.queued" :key="message.key"><span>已排队</span><p>{{ message.text }}</p>
          <button class="icon-control" type="button" :disabled="busy" aria-label="移除待处理消息" title="移除待处理消息"
            @click="removeQueued(message.key)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m7 7 10 10M17 7 7 17"/></svg></button>
        </li>
      </ul>
      <form v-if="canSend" class="reply" aria-label="继续对话" @submit.prevent="submit">
        <textarea v-model="answer" ref="input" aria-label="继续对话" maxlength="800" rows="2" required
          :placeholder="waitingRead ? '继续提问，结束当前观察（不取消任务）' : canQueue ? '追加消息，等待当前处理完成' : '继续提问或补充条件'" @keydown.enter="enter" />
        <div class="reply-controls">
          <AssistantModelPicker v-if="selected.model_target && !legacyArchive" :connections="modelOptions || []"
            :pinned="selected.model_target" :loading="modelsLoading" :disabled="busy || modelSwitchDisabled"
            @choose="startNewModel" />
          <span v-else class="muted legacy-hint">旧版记录 · 外发前仍需确认</span>
          <button v-if="!terminal.has(selected.status)" class="icon-control stop" type="button" :disabled="busy"
            aria-label="停止助手" title="停止助手" @click="act('cancel')">
            <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="1.4"/></svg>
          </button>
          <button class="primary send icon-control" type="submit" :disabled="busy || !answer.trim()"
            :aria-label="canQueue ? '排队追加' : '发送后续消息'" :title="canQueue ? '排队追加' : '发送后续消息'">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5m-6 6 6-6 6 6"/></svg>
          </button>
        </div>
      </form>
      <button v-else-if="!terminal.has(selected.status)" class="quiet" type="button" :disabled="busy" @click="act('cancel')">停止助手</button>
    </footer>
  </section>
</template>

<style scoped>
.adaptive { --accent:#232329; --line:#e5e5e8; --muted:#626572; --wash:#f6f6f8; position:relative;
  width:100%; flex:1; min-height:0; display:grid; grid-template-rows:auto minmax(0,1fr) auto; color:#24242b; }
.session-meta,.chat-controls { width:min(100%,760px); margin-inline:auto; padding-inline:20px; box-sizing:border-box; }
.session-meta { display:flex; align-items:center; justify-content:space-between; color:var(--muted); font-size:12px; min-height:36px; }
.chat-feed { min-height:0; overflow:auto; overscroll-behavior:contain; padding:14px 20px 24px; }
.chat-feed > * { max-width:720px; margin-inline:auto; }
.messages { display:grid; gap:18px; }
.history-divider { display:flex; align-items:center; justify-content:center; gap:12px; margin:2px auto 22px; }
.history-divider::before,.history-divider::after { content:""; flex:1; min-width:0; height:1px; background:var(--line); }
.adaptive button.older { appearance:none; display:inline-flex; align-items:center; justify-content:center; gap:6px;
  flex:none; max-width:100%; min-width:144px; min-height:36px; padding:7px 14px; box-sizing:border-box;
  background:#fff; color:#4f5261; border:1px solid #dedee5; border-radius:999px; font:inherit;
  font-size:13px; font-weight:550; line-height:1.3; cursor:pointer; transition:background-color .16s,border-color .16s,color .16s; }
.adaptive button.older:hover:not(:disabled) { background:var(--wash); border-color:#bfc1cb; color:var(--accent); }
.adaptive button.older:active:not(:disabled) { background:#ebebf0; }
.adaptive button.older:disabled { cursor:default; color:var(--muted); background:var(--wash); }
.adaptive button.older svg { width:16px; height:16px; flex:none; }
.history-spinner { animation:history-spin .85s linear infinite; }
@keyframes history-spin { to { transform:rotate(360deg); } }
@media(prefers-reduced-motion:reduce) {
  .adaptive button.older { transition:none; }
  .history-spinner { animation:none; }
}
.message { min-width:0; width:fit-content; max-width:96%; }
.message p,.assistant-fallback { margin:0; white-space:pre-wrap; overflow-wrap:anywhere; font-size:14px; line-height:1.65; }
.message.user { justify-self:end; background:var(--wash); padding:9px 14px; border-radius:15px 15px 4px 15px; }
.assistant-label { display:block; font-size:11px; font-weight:650; color:var(--muted); margin-bottom:4px; }
.assistant-fallback { margin-top:16px; }
.adaptive .muted { color:var(--muted); font-size:12px; }
.warning { border-left:2px solid #ad7a3c; padding:6px 10px; }
.adaptive pre,.adaptive dd { white-space:pre-wrap; overflow-wrap:anywhere; word-break:break-word; }
.adaptive pre { max-height:220px; overflow:auto; border:0; background:var(--wash); border-radius:7px; padding:8px; font-size:12px; }
.adaptive dl { display:grid; grid-template-columns:minmax(64px,max-content) minmax(0,1fr); gap:4px 9px; margin:10px 0; font-size:13px; }
.adaptive dd { margin:0; }
.adaptive .review-card { margin-top:16px; padding:12px; border:1px solid var(--line); border-radius:12px; background:#fff; }
.review-title { display:flex; flex-wrap:wrap; gap:3px 9px; align-items:baseline; }
.review-title b { font-weight:660; }
.review-title span,.endpoint { color:var(--muted); font-size:12px; margin:3px 0 6px; overflow-wrap:anywhere; }
.adaptive details { margin:6px 0; }
.adaptive summary { cursor:pointer; color:#4f5261; font-size:13px; }
.adaptive .actions { display:flex; gap:6px; flex-wrap:wrap; margin-top:8px; }
.adaptive button.primary { color:#fff; background:var(--accent); border:1px solid var(--accent); font-weight:640;
  font-size:12px; padding:5px 9px; min-height:32px; border-radius:7px; }
.adaptive button.primary:hover:not(:disabled) { background:#414149; }
.adaptive button.quiet,.adaptive button.icon-control { color:var(--muted); }
.adaptive button.icon-control { display:inline-grid; place-items:center; width:32px; height:32px; padding:0; flex:none; }
.adaptive button.icon-control:hover:not(:disabled),.adaptive button.quiet:hover:not(:disabled) { background:#eeeef2; }
.adaptive button.icon-control.send { color:#fff; background:var(--accent); }
.adaptive button:focus-visible,.adaptive summary:focus-visible { outline:2px solid #5a5f76; outline-offset:2px; }
.adaptive svg { width:17px; height:17px; stroke:currentColor; stroke-width:1.7; stroke-linecap:round; stroke-linejoin:round; fill:none; }
.chat-controls { align-self:end; padding-bottom:14px; padding-top:3px; }
.reply { border:1px solid #d9d9df; border-radius:14px; padding:8px; background:#fff; box-shadow:0 3px 12px #302b4410; }
.reply:focus-within { border-color:#828496; }
.reply textarea { display:block; width:100%; min-width:0; padding:2px 5px; box-sizing:border-box; font:inherit; border:0; outline:0;
  background:transparent; color:inherit; resize:vertical; min-height:42px; max-height:110px; }
.reply-controls { display:flex; gap:5px; align-items:center; }
.reply-controls .model-picker,.legacy-hint { margin-right:auto; }
.legacy-hint { padding-left:5px; }
.queued { margin:0 0 7px; padding:0; list-style:none; max-height:100px; overflow:auto; }
.queued li { display:flex; align-items:center; gap:9px; border:1px solid var(--line); padding:1px 5px 1px 9px;
  border-radius:8px; margin-top:3px; font-size:12px; }
.queued li span { color:var(--muted); flex:none; }
.queued p { margin:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; flex:1; }
.adaptive .activity-line { color:var(--muted); font-size:12px; min-width:0; margin:0; align-self:start;
  border-left:1px solid var(--line); padding-left:8px; }
.activity-line details,.activity-line p { margin:0; min-width:0; }
.activity-line summary { font-size:12px; }
.activity-line ol { list-style:none; margin:5px 0 1px; padding:2px 0 0 11px; }
.activity-line li { margin-bottom:4px; }
.activity-line dl { border-left:1px solid var(--line); padding:4px 8px; font-size:12px; }
@media(max-width:550px) {
  .session-meta,.chat-controls,.chat-feed { padding-inline:12px; }
  .adaptive button.icon-control { width:38px; height:38px; }
  .adaptive button.older { min-height:44px; }
  .history-divider { gap:8px; }
}
</style>
