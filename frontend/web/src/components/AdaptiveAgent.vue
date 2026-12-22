<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from "vue";
import { api, ctx, navigate } from "@/stores/app";
import { errorMessage } from "@/api/client";

type Connection = { id: string; name: string; model: string; endpoint: string };
const props = defineProps<{ choices: Connection[]; preferred?: string; goal?: string }>();
const emit = defineEmits<{ setup: []; workflow: [id?: string] }>();
const scope = ctx.workspace!.id;
const path = "/workspaces/" + encodeURIComponent(scope) + "/adaptive-agents";
const model = ref(props.choices.find(row => row.id === props.preferred)?.id || props.choices[0]?.id || "");
const goal = ref((props.goal || "").slice(0, 800));
const answer = ref(""), permit = ref(false), busy = ref(false), error = ref("");
type State = {
  id: string; goal: string; status: string; revision: number; round_count: number; round_limit: number;
  model_status?: string; preview_stale?: boolean; restricted?: boolean; workflow_id?: string;
  preview?: { request_id: string; digest: string; expires_at: string; details: {
    connection: Connection; text: string; system: string; max_tokens: number } };
  pending?: { tool?: string; nonce?: string; summary?: Record<string, unknown>; message?: string; note?: string;
    question?: string; path?: string; reusable?: boolean; expires?: string };
  trace?: Array<{ label: string; tool?: string; value?: Record<string, unknown>; at: string }>;
};
const records = ref<State[]>([]), selected = ref<State | null>(null);
const labels: Record<string, string> = { planning: "准备下一轮", model: "模型步骤", tool: "处理工具选择", tool_approval: "等待批准工具",
  waiting_experiment: "等待工作流结果", input: "需要你的输入", done: "已完成", failed: "已停止", cancelled: "已取消" };
const tools: Record<string, string> = { find_data: "查找数据版本", find_models: "查找模型版本", find_resources: "查询资源",
  find_jobs: "查询本人训练", propose_experiment: "创建实验计划", observe_experiment: "读取实验结果" };
const terminal = new Set(["done", "failed", "cancelled"]);
let interval: ReturnType<typeof setInterval> | undefined, disposed = false;
const onScope = () => !disposed && ctx.workspace?.id === scope;
function key() { return Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, "0")).join(""); }
let requestKey = key();
watch([() => props.choices, () => props.preferred], ([choices, preferred]) => {
  if (!choices.some(row => row.id === model.value)) model.value = choices.find(row => row.id === preferred)?.id || choices[0]?.id || "";
});
async function list() {
  const { data } = await api.request<State[]>(path);
  if (onScope()) records.value = data;
}
async function load(id: string) {
  const { data } = await api.request<State>(path + "/" + encodeURIComponent(id));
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
    if (onScope()) { selected.value = state; answer.value = ""; }
  });
}
async function refresh() {
  if (!onScope() || busy.value || document.hidden) return;
  try {
    const id = selected.value?.id;
    if (id && selected.value && !terminal.has(selected.value.status)) {
      const state = await load(id);
      if (onScope() && !busy.value && selected.value?.id === id && state.revision >= selected.value.revision)
        selected.value = state;
    }
    await list();
  } catch (err) { if (onScope() && !busy.value) error.value = errorMessage(err); }
}
async function create() {
  if (!model.value || !goal.value.trim()) return;
  await update(async () => {
    const { data } = await api.request<State>(path, { method: "POST", body: {
      key: requestKey, goal: goal.value.trim(), connection_id: model.value, allow_experiment: permit.value } });
    if (onScope()) { selected.value = data; requestKey = key(); await list(); }
  });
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
    if (onScope()) { selected.value = data; answer.value = ""; await list(); }
  });
}
function jump(target: string) {
  if (["/datasets/new", "/datasets/new?source=hf", "/models", "/runs", "/monitor"].includes(target)) navigate(target);
}
onMounted(() => { void refresh(); interval = setInterval(refresh, 1750); });
onUnmounted(() => { disposed = true; clearInterval(interval); });
</script>

<template>
  <section class="adaptive" aria-label="智能执行">
    <h2>智能执行</h2>
    <p>模型根据平台回执选择下一步。每次给模型发什么、发到哪里，都先由你确认。</p>
    <p v-if="error" role="alert" class="danger">{{ error }}</p>
    <label>已有智能执行
      <select :value="selected?.id || ''" :disabled="busy" aria-label="已有智能执行"
        @change="select(($event.target as HTMLSelectElement).value)">
        <option value="" disabled>选择记录</option>
        <option v-for="row in records" :key="row.id" :value="row.id">{{ row.goal }} · {{ labels[row.status] }}</option>
      </select>
    </label>
    <form v-if="!selected" aria-label="创建智能执行" @submit.prevent="create">
      <template v-if="choices.length">
        <label>使用模型
          <select v-model="model" required aria-label="使用模型">
            <option v-for="choice in choices" :key="choice.id" :value="choice.id">{{ choice.name }} · {{ choice.model }}</option>
          </select>
        </label>
        <label>实验目标或平台问题
          <textarea v-model="goal" aria-label="实验目标或平台问题" maxlength="800" required
            placeholder="例如：找合适的文本分类数据和模型，帮我训练并做独立评估" />
        </label>
        <label class="check"><input v-model="permit" type="checkbox" /> 允许助手提出实验计划（创建仍需确认）</label>
        <button class="action" type="submit" :disabled="busy || !model || !goal.trim()">创建智能执行</button>
      </template>
      <template v-else>
        <p>这个空间没有可用的模型连接。你可以配置模型，或使用不依赖模型的实验工作流。</p>
        <div class="actions">
          <button type="button" class="quiet" @click="emit('setup')">打开模型设置</button>
          <button type="button" class="quiet" @click="emit('workflow')">打开确定性实验工作流</button>
        </div>
      </template>
    </form>
    <article v-else aria-label="智能体进度">
      <h3>{{ selected.goal }}</h3>
      <p aria-live="polite">{{ labels[selected.status] || selected.status }} · {{ selected.round_count }} / {{ selected.round_limit }} 轮</p>
      <p v-if="selected.restricted" role="status">业务权限已变化，现有回执不能继续显示或外发。</p>
      <p v-if="selected.preview_stale" role="alert">该模型预览已失效，请取消后新建，不会自动发送。</p>
      <p v-if="selected.pending?.message && selected.status === 'failed'" role="alert">{{ selected.pending.message }}</p>
      <section v-if="selected.preview" class="card" aria-label="本轮模型外发预览">
        <h4>发送给 {{ selected.preview.details.connection.name }} · {{ selected.preview.details.connection.model }}？</h4>
        <p>服务地址：{{ selected.preview.details.connection.endpoint }} · 输出上限 {{ selected.preview.details.max_tokens }} Token</p>
        <p>本次到期：{{ new Date(selected.preview.expires_at).toLocaleString() }}</p>
        <pre>{{ selected.preview.details.text }}</pre>
        <details><summary>附带系统指令</summary><pre>{{ selected.preview.details.system }}</pre></details>
        <button class="action" :disabled="busy" @click="act('model-confirm')">确认本轮外发</button>
      </section>
      <p v-else-if="selected.status === 'model' && ['queued','running'].includes(selected.model_status || '')">已确认，等待模型选择下一步。</p>
      <section v-if="selected.status === 'tool_approval' && selected.pending?.nonce" class="card" aria-label="智能体工具批准">
        <h4>需要批准：{{ tools[selected.pending.tool || ''] }}</h4>
        <dl><template v-for="(value, name) in selected.pending.summary" :key="name">
          <dt>{{ name }}</dt><dd>{{ typeof value === "object" ? JSON.stringify(value, null, 2) : value }}</dd>
        </template></dl>
        <div class="actions">
          <button class="action" :disabled="busy" @click="act('decision','once')">仅同意这一次</button>
          <button v-if="selected.pending.reusable" class="quiet" :disabled="busy" @click="act('decision','always')">在本空间永久允许</button>
          <button class="quiet" :disabled="busy" @click="act('decision','deny')">拒绝并结束</button>
        </div>
      </section>
      <form v-if="selected.status === 'input' && !selected.restricted" aria-label="补充执行条件" @submit.prevent="act('resume')">
        <p v-if="selected.pending?.question">{{ selected.pending.question }}</p>
        <button v-if="selected.pending?.path" type="button" class="quiet" @click="jump(selected.pending.path)">打开建议页面</button>
        <label>补充条件 <textarea v-model="answer" aria-label="补充条件" maxlength="800" required /></label>
        <button class="action" type="submit" :disabled="busy || !answer.trim()">继续执行（先预览）</button>
      </form>
      <p v-if="selected.pending?.note && selected.status === 'done'"><b>模型说明：</b>{{ selected.pending.note }}</p>
      <div class="actions">
        <button v-if="selected.workflow_id" type="button" class="quiet" @click="emit('workflow', selected.workflow_id)">打开相关实验工作流</button>
        <button v-if="!terminal.has(selected.status)" class="quiet" :disabled="busy" @click="act('cancel')">停止智能执行</button>
        <button class="quiet" :disabled="busy" @click="selected = null; answer = ''; error = ''">新建智能执行</button>
      </div>
      <details v-if="selected.trace?.length" open>
        <summary>工具调用与平台回执（{{ selected.trace.length }}）</summary>
        <ol><li v-for="(event, i) in selected.trace" :key="i">
          {{ event.label }}<template v-if="event.tool"> · {{ tools[event.tool] || event.tool }}</template>
          <pre v-if="event.value">{{ JSON.stringify(event.value, null, 2) }}</pre>
        </li></ol>
      </details>
    </article>
  </section>
</template>

<style scoped>
.adaptive { width:min(100%,840px); margin:0 auto; flex:1; overflow:auto; box-sizing:border-box; padding:16px; }
.adaptive label { display:grid; gap:5px; margin:8px 0; }
.adaptive label.check { display:flex; align-items:center; }
.adaptive select,.adaptive textarea { box-sizing:border-box; width:100%; padding:8px; border:1px solid #cbd5df; border-radius:6px; font:inherit; background:white; color:inherit; }
.adaptive textarea { min-height:66px; }
.adaptive pre,.adaptive dd { white-space:pre-wrap; overflow-wrap:anywhere; }
.adaptive dl { display:grid; grid-template-columns:minmax(84px,max-content) minmax(0,1fr); gap:4px 10px; }
.adaptive dd { margin:0; }
.adaptive .card { border:1px solid #d8e0e8; border-radius:8px; padding:10px; margin:10px 0; }
.adaptive .actions { display:flex; gap:8px; flex-wrap:wrap; }
.adaptive details { margin:12px 0; }
@media(max-width:600px){ .adaptive { padding:12px; } }
</style>
