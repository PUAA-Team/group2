<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { api, ctx, navigate } from "@/stores/app";
import { errorMessage } from "@/api/client";
import AdaptiveAgent from "@/components/AdaptiveAgent.vue";


const workspace = ctx.workspace!.id;
const path = "/workspaces/" + encodeURIComponent(workspace) + "/agent-workflows";
const active = ["runnable", "waiting", "approval", "fetching", "failed"];
const states: Record<string, string> = {
  runnable: "待执行", waiting: "等待任务", approval: "等待批准", fetching: "下载中",
  succeeded: "已完成", failed: "未完成", cancelled: "已取消", complete: "完成", approved: "已批准",
  denied: "未批准", retry: "重新运行",
};
type Event = { step: string; label: string; status: string; target?: string; reason?: string; observed?: string; at: string };
type Approval = { nonce?: string; can_always?: boolean; expires_at?: string; label?: string; summary?: Record<string, unknown> };
type Flow = { id: string; name: string; status: string; revision: number; label: string; created_at: string; retries: number;
  restricted?: boolean; approval?: Approval; trace?: Event[];
  context?: Record<string, any>; error?: { message?: string } };
const busy = ref(false), error = ref("");
const selected = ref<Flow | null>(null);
const records = ref<Flow[]>([]);
const archivedRuns = ref<{ id: string; goal: string; engine: string }[]>([]);
const archivedRunId = ref("");
const listError = ref("");
const showCancel = ref(false);
const preview = computed(() => selected.value?.approval?.nonce ? selected.value.approval : null);
const actionLabel = (status: string) => states[status] || status;
const activeSelection = computed(() => selected.value ? active.includes(selected.value.status) : false);
let refreshTimer: ReturnType<typeof setInterval> | undefined, stopped = false;
function scoped() { return !stopped && workspace === ctx.workspace?.id; }
async function loadRecords() {
  listError.value = "";
  const results = await Promise.allSettled([
    api.request<Flow[]>(path),
    api.request<{ id: string; goal: string; engine: string }[]>("/workspaces/" + encodeURIComponent(workspace) + "/adaptive-agents"),
  ]);
  if (!scoped()) return;
  const [plans, runs] = results;
  if (plans.status === "fulfilled") records.value = plans.value.data;
  if (runs.status === "fulfilled") archivedRuns.value = runs.value.data.filter(row => row.engine === "legacy");
  const failure = results.find(row => row.status === "rejected");
  if (failure?.status === "rejected") listError.value = errorMessage(failure.reason);
}
function selectArchivedRun(id: string) {
  if (busy.value || !scoped()) return;
  selected.value = null;
  archivedRunId.value = id;
}
async function get(id: string) {
  const { data } = await api.request<Flow>(path + "/" + encodeURIComponent(id));
  return data;
}
async function selectFlow(id: string) {
  if (!id || busy.value || !scoped()) return;
  busy.value = true; error.value = ""; showCancel.value = false; archivedRunId.value = "";
  try {
    const data = await get(id);
    if (scoped()) { selected.value = data; }
  } catch (err) { if (scoped()) error.value = errorMessage(err); }
  finally { busy.value = false; }
}
async function refresh() {
  if (busy.value || !scoped() || document.hidden) return;
  try {
    const id = selected.value?.id;
    if (id && activeSelection.value) {
      const data = await get(id);
      if (scoped() && !busy.value && selected.value?.id === id && data.revision >= selected.value.revision)
        selected.value = data;
    }
  } catch (err) { if (scoped() && !busy.value) error.value = errorMessage(err); }
}
async function change(action: "decision" | "cancel" | "retry", mode?: "once" | "always" | "deny") {
  const item = selected.value;
  if (!item || busy.value || !scoped()) return;
  const nonce = preview.value?.nonce;
  if (action === "decision" && !nonce) return;
  busy.value = true; error.value = "";
  try {
    const body = action === "decision" ? { nonce, mode } : { revision: item.revision };
    const { data } = await api.request<Flow>(path + "/" + encodeURIComponent(item.id) + "/" + action,
                                           { method: "POST", body });
    if (scoped()) { selected.value = data; showCancel.value = false; void loadRecords(); }
  } catch (err) { if (scoped()) error.value = errorMessage(err); }
  finally { busy.value = false; }
}
function openRun(id?: string) { if (id && /^job_[a-f0-9]+$/.test(id)) navigate("/runs/" + id); }
function display(value: unknown) { return value == null ? "—" : typeof value === "object" ? JSON.stringify(value, null, 2) : String(value); }
onMounted(() => {
  void loadRecords();
  refreshTimer = setInterval(refresh, 1800);
});
onUnmounted(() => { stopped = true; clearInterval(refreshTimer); });
</script>

<template>
  <section class="workflow" aria-label="既有实验档案">
    <h1>既有实验档案</h1>
    <p>只显示当前账号已经创建的实验。此页面不能启动新实验。</p>
    <p v-if="listError" role="alert">{{ listError }} <button type="button" @click="loadRecords">重试</button></p>
    <label v-if="records.length">选择之前的记录
      <select :value="selected?.id || ''" :disabled="busy" @change="selectFlow(($event.target as HTMLSelectElement).value)">
        <option value="" disabled>请选择</option>
        <option v-for="item in records" :key="item.id" :value="item.id">{{ item.name }}</option>
      </select>
    </label>
    <label v-if="archivedRuns.length">选择旧版助手会话
      <select :value="archivedRunId" :disabled="busy" @change="selectArchivedRun(($event.target as HTMLSelectElement).value)">
        <option value="" disabled>请选择</option>
        <option v-for="row in archivedRuns" :key="row.id" :value="row.id">{{ row.goal }}</option>
      </select>
    </label>
    <p v-if="!records.length && !archivedRuns.length && !listError">当前没有旧记录。</p>
    <AdaptiveAgent v-if="archivedRunId" :key="archivedRunId" :initial-run="archivedRunId" legacy-archive @changed="loadRecords" />
    <p v-if="error" role="alert" class="danger">{{ error }}</p>
    <p v-if="!selected && busy" role="status">正在读取旧实验…</p>

    <article v-if="selected" aria-label="实验进度">
      <h3>{{ selected.name }}</h3>
      <p aria-live="polite">{{ actionLabel(selected.status) }} · {{ selected.label }}</p>
      <p v-if="selected.restricted" role="status">当前业务权限不足，不能展示实验细节。</p>
      <p v-if="selected.error?.message" class="danger" role="alert">{{ selected.error.message }}</p>
      <section v-if="preview" class="wf-review" aria-label="工作流批准">
        <h4>需要批准：{{ preview.label }}</h4>
        <dl>
          <template v-for="(value, key) in preview.summary" :key="key"><dt>{{ key }}</dt><dd>{{ display(value) }}</dd></template>
          <dt>到期</dt><dd>{{ new Date(preview.expires_at || '').toLocaleString() }}</dd>
        </dl>
        <div class="wf-actions">
          <button class="action" :disabled="busy" @click="change('decision', 'once')">仅同意这一次</button>
          <button v-if="preview.can_always" class="quiet" :disabled="busy" @click="change('decision', 'always')">在本空间永久允许</button>
          <button class="quiet" :disabled="busy" @click="change('decision', 'deny')">拒绝并结束实验</button>
        </div>
      </section>
      <section v-if="selected.context?.report" aria-label="实验报告">
        <h4>实验报告</h4>
        <p>独立评估样本：{{ selected.context.report.eval_samples }}</p>
        <dl v-for="part in ['train', 'evaluate']" :key="part">
          <dt>{{ part === 'train' ? "训练结果" : "独立评估结果" }}</dt>
          <dd v-if="!Object.keys(selected.context.report[part] || {}).length">Worker 未报告可汇总数值，详见任务。</dd>
          <dd v-else>{{ display(selected.context.report[part]) }}</dd>
        </dl>
        <p v-if="selected.context.report.service_status">汇总时内部服务已就绪。</p>
      </section>
      <div class="wf-actions">
        <button v-if="selected.context?.train_job_id" class="quiet" @click="openRun(selected.context.train_job_id)">打开训练任务</button>
        <button v-if="selected.context?.evaluate_job_id" class="quiet" @click="openRun(selected.context.evaluate_job_id)">打开评估任务</button>
        <button v-if="selected.context?.service_job_id" class="quiet" @click="openRun(selected.context.service_job_id)">打开推理任务</button>
        <button v-if="selected.status === 'failed' && selected.retries < 3" class="action" :disabled="busy || selected.restricted" @click="change('retry')">从失败步骤重试</button>
        <button v-if="activeSelection && selected.status !== 'failed' && !showCancel" class="quiet" :disabled="busy" @click="showCancel = true">取消旧实验</button>
      </div>
      <div v-if="showCancel">
        <p>取消后不再推进；已经入队的任务保留，可在任务页面停止。</p>
        <button class="quiet danger" :disabled="busy" @click="change('cancel')">确认取消旧实验</button>
        <button class="quiet" @click="showCancel = false">保留</button>
      </div>
      <details v-if="selected.trace?.length" open>
        <summary>工具调用与检查点（{{ selected.trace.length }}）</summary>
        <ol>
          <li v-for="(event, i) in selected.trace" :key="i">
            {{ event.label }} · {{ actionLabel(event.status) }}<template v-if="event.reason"> · {{ event.reason }}</template>
            <time :datetime="event.at">{{ new Date(event.at).toLocaleTimeString() }}</time>
          </li>
        </ol>
      </details>
    </article>
  </section>
</template>

<style scoped>
.workflow{ width:min(100%, 840px); margin:0 auto; padding:16px; overflow:auto; flex:1; box-sizing:border-box; }
.workflow h1,.workflow h2,.workflow h3,.workflow h4 { margin:.55em 0; }
.workflow p { margin:.65em 0; }
.workflow button { padding:7px 10px; border:1px solid #dce3ed; border-radius:7px; background:white; color:#223956; }
.workflow button.action { color:white; background:#243653; }
.workflow button:disabled { opacity:.55; }
.wf-header,.wf-actions,.wf-checks{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.wf-header{justify-content:space-between}
.wf-fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:16px 0}
.workflow label{display:grid;gap:4px}
.workflow input:not([type=checkbox]),.workflow select{width:100%;box-sizing:border-box;padding:7px 9px;border:1px solid #cbd5df;border-radius:6px;background:white;color:inherit;min-width:0;font:inherit}
.wf-checks label{display:flex;align-items:center}
.wf-wide{grid-column:1/-1}
.wf-review{border:1px solid #d8e0e8;border-radius:8px;padding:10px;margin:8px 0}
.workflow dl{display:grid;grid-template-columns:minmax(84px, max-content) minmax(0,1fr);gap:5px 12px}
.workflow dd{margin:0;overflow-wrap:anywhere;white-space:pre-wrap}
.workflow details{margin:12px 0}
.workflow li{margin:.35em 0}
.workflow time{margin-inline-start:8px;font-variant-numeric:tabular-nums}
@media(max-width:600px){.wf-fields{grid-template-columns:1fr}.workflow{padding:12px}}
</style>
