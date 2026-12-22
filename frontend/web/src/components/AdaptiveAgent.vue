<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { api, ctx, navigate } from "@/stores/app";
import { errorMessage } from "@/api/client";

type Connection = { id: string; name: string; model: string; endpoint: string };
const props = defineProps<{ initialRun: string; legacyArchive?: boolean }>();
const emit = defineEmits<{ changed: [] }>();
const scope = ctx.workspace!.id;
const path = "/workspaces/" + encodeURIComponent(scope) + "/adaptive-agents";
const answer = ref(""), busy = ref(false), error = ref("");
type State = {
  id: string; goal: string; engine: "direct" | "legacy"; status: string; revision: number; round_count: number; round_limit: number;
  model_status?: string; preview_stale?: boolean; restricted?: boolean;
  preview?: { request_id: string; digest: string; expires_at: string; details: {
    connection: Connection; text: string; system: string; max_tokens: number } };
  pending?: { tool?: string; nonce?: string; summary?: Record<string, unknown>; message?: string; note?: string;
    question?: string; path?: string; reusable?: boolean; expires?: string };
  observations?: { observe_job?: Record<string,{ kind: string; status: string; metrics?: Record<string, number>; artifact_ready?: boolean }> };
  trace?: Array<{ label: string; tool?: string; value?: Record<string, unknown>; at: string; links?: Array<{ path: string; label: string }> }>;
};
const selected = ref<State | null>(null);
const jobReceipts = computed(() => Object.entries(selected.value?.observations?.observe_job || {}));
const jobStatus: Record<string, string> = { succeeded: "成功", failed: "失败", cancelled: "已取消",
  stopped: "已停止", wait_timeout: "等待超时", draft: "草稿" };
const metricLabels: Record<string, string> = { accuracy: "准确率", macro_f1: "Macro F1", loss: "Loss", samples: "样本数", sample_count: "样本数" };
function metricValue(name: string, value: number) {
  return name === "accuracy" && value >= 0 && value <= 1 ? `${Number((value * 100).toFixed(2))}%` : String(value);
}
const labels: Record<string, string> = { planning: "准备下一轮", model: "模型步骤", tool: "处理工具选择", tool_approval: "等待批准工具",
  waiting_experiment: "等待旧实验结果", waiting_tool: "等待平台任务", input: "需要你的输入", done: "已完成", failed: "已停止", cancelled: "已取消" };
const tools: Record<string, string> = { find_data: "查找数据版本", find_models: "查找模型版本", find_resources: "查询资源",
  find_jobs: "查询本人训练", split_data: "划分独立数据", observe_data: "查看处理结果", publish_data: "保存处理后数据",
  create_train: "创建训练草稿", submit_job: "提交任务", observe_job: "观察任务及产物",
  create_eval: "创建评估草稿", finish: "完成", propose_experiment: "旧实验计划", observe_experiment: "读取旧实验结果" };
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
    if (onScope()) { selected.value = data; answer.value = ""; emit("changed"); }
  });
}
function jump(target: string) {
  if (["/datasets/new", "/datasets/new?source=hf", "/models", "/runs", "/monitor"].includes(target)) navigate(target);
}
onMounted(() => {
  void select(props.initialRun);
  interval = setInterval(refresh, 1750);
});
onUnmounted(() => { disposed = true; clearInterval(interval); });
</script>

<template>
  <section class="adaptive" aria-label="助手会话">
    <p v-if="error" role="alert" class="danger">{{ error }}</p>
    <p v-if="!selected && busy" role="status">正在读取会话…</p>
    <button v-if="!selected && error" class="quiet" type="button" @click="select(initialRun)">重试加载</button>
    <article v-if="selected" aria-label="智能体进度">
      <h3 class="goal-bubble">{{ selected.goal }}</h3>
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
          <dt>{{ displayKey[name] || name }}</dt><dd>{{ typeof value === "object" ? JSON.stringify(value, null, 2) : value }}</dd>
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
      <section v-if="jobReceipts.length" class="card job-receipts" aria-label="平台执行结果">
        <h4>平台执行结果</h4>
        <div v-for="[id, job] in jobReceipts" :key="id" class="receipt-row">
          <b>{{ job.kind === "train" ? "训练" : "独立评估" }} · {{ jobStatus[job.status] || job.status }}</b>
          <span v-if="job.artifact_ready">训练产物可用</span>
          <dl v-if="Object.keys(job.metrics || {}).length">
            <template v-for="(value, name) in job.metrics" :key="name">
              <dt>{{ metricLabels[name] || name }}</dt><dd>{{ metricValue(name, value) }}</dd>
            </template>
          </dl>
        </div>
      </section>
      <p v-if="selected.pending?.note && selected.status === 'done'"><b>模型说明：</b>{{ selected.pending.note }}</p>
      <div class="actions">
        <button v-if="!terminal.has(selected.status)" class="quiet" :disabled="busy" @click="act('cancel')">停止智能执行</button>
      </div>
      <details v-if="selected.trace?.length" >
        <summary>工具调用与平台回执（{{ selected.trace.length }}）</summary>
        <ol><li v-for="(event, i) in selected.trace" :key="i">
          {{ event.label }}<template v-if="event.tool"> · {{ tools[event.tool] || event.tool }}</template>
          <pre v-if="event.value">{{ JSON.stringify(event.value, null, 2) }}</pre>
          <template v-for="link in event.links" :key="link.path">
            <button v-if="localLink(link.path)" type="button" class="quiet" @click="navigate(link.path)">{{ link.label }}</button>
          </template>
        </li></ol>
      </details>
    </article>
  </section>
</template>

<style scoped>
.adaptive { width:min(100%,840px); margin:0 auto; flex:1; overflow:auto; box-sizing:border-box; padding:16px; }
.goal-bubble { margin:0 0 16px auto; max-width:92%; width:fit-content; border-radius:16px 16px 4px 16px; padding:10px 15px; background:#edf2fb; font-size:inherit; font-weight:550; white-space:pre-wrap; }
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
.receipt-row + .receipt-row { border-top:1px solid #e5eaf0; margin-top:9px; padding-top:9px; }
.receipt-row span { margin-left:8px; color:#556274; }
.receipt-row dl { margin:4px 0; }
@media(max-width:600px){ .adaptive { padding:12px; } }
</style>
