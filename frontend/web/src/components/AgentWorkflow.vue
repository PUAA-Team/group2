<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { api, ctx, navigate } from "@/stores/app";
import { errorMessage } from "@/api/client";

const props = defineProps<{ goal?: string; initialFlow?: string }>();
const workspace = ctx.workspace!.id;
const base = "/workspaces/" + encodeURIComponent(workspace);
const path = base + "/agent-workflows";
const active = ["runnable", "waiting", "approval", "fetching", "failed"];
const states: Record<string, string> = {
  runnable: "待执行", waiting: "等待任务", approval: "等待批准", fetching: "下载中",
  succeeded: "已完成", failed: "未完成", cancelled: "已取消", complete: "完成", approved: "已批准",
  denied: "未批准", retry: "重新运行",
};
type Choice = { id: string; name: string; task_type: string; trainer_id?: string; number?: number; version?: string; provenance?: { partition?: string } };
type Event = { step: string; label: string; status: string; target?: string; reason?: string; observed?: string; at: string };
type Approval = { nonce?: string; can_always?: boolean; expires_at?: string; label?: string; summary?: Record<string, unknown> };
type Flow = { id: string; name: string; status: string; revision: number; label: string; created_at: string; retries: number;
  restricted?: boolean; approval?: Approval; trace?: Event[];
  context?: Record<string, any>; error?: { message?: string }; source?: string;
  plan?: { model_version_id: string; dataset_version_id?: string; evaluation_version_id?: string;
    device_kind: "cpu" | "cuda"; config: { epochs: number; batch_size: number; learning_rate: number; seed: number };
    clean: boolean; service: boolean } };
const busy = ref(false), error = ref(""), optionsError = ref("");
const rows = ref<Flow[]>([]), selected = ref<Flow | null>(null);
const models = ref<Choice[]>([]), datasets = ref<Choice[]>([]);
const types = ref<string[]>([]);
const creating = ref(true), name = ref((props.goal || "").slice(0, 85));
const modelId = ref(""), dataId = ref(""), testId = ref("");
const source = ref("local"), clean = ref(false), service = ref(false);
const repo = ref(""), revision = ref(""), file = ref(""), datasetName = ref("");
const device = ref<"cpu" | "cuda">("cpu"), epochs = ref(3), batch = ref(8), learningRate = ref(0.01), seed = ref(42);
const showCancel = ref(false);
const canWrite = computed(() => ["datasets.read", "models.read", "training.read", "training.write"]
  .every(action => ctx.access.actions.includes(action)));
const canPrepare = computed(() => ctx.access.actions.includes("datasets.write"));
const canService = computed(() => ["services.read", "services.write"].every(action => ctx.access.actions.includes(action)));
const allowedModels = computed(() => models.value.filter(item => types.value.includes(item.task_type) && item.trainer_id));
const model = computed(() => allowedModels.value.find(item => item.id === modelId.value));
const trainOptions = computed(() => datasets.value.filter(item => item.task_type === model.value?.task_type &&
  !["validation", "test"].includes(item.provenance?.partition || "")));
const testOptions = computed(() => datasets.value.filter(item => item.task_type === model.value?.task_type &&
  item.id !== dataId.value && !["validation", "train"].includes(item.provenance?.partition || "")));
const preview = computed(() => selected.value?.approval?.nonce ? selected.value.approval : null);
const actionLabel = (status: string) => states[status] || status;
const activeSelection = computed(() => selected.value ? active.includes(selected.value.status) : false);
let refreshTimer: ReturnType<typeof setInterval> | undefined, stopped = false;
let requestKey = newKey();
function newKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), value => value.toString(16).padStart(2, "0")).join("");
}
function scoped() { return !stopped && workspace === ctx.workspace?.id; }
watch(modelId, () => {
  dataId.value = testId.value = "";
  if (model.value?.trainer_id === "qwen-lora-v1") device.value = "cuda";
});
watch(dataId, () => { if (dataId.value === testId.value) testId.value = ""; });
async function options() {
  if (!canWrite.value) return;
  try {
    const { data } = await api.request<{ models: Choice[]; datasets: Choice[]; allowed_training_types: string[] }>(base + "/job-options");
    if (!scoped()) return;
    models.value = data.models; datasets.value = data.datasets; types.value = data.allowed_training_types;
    const goal = (props.goal || "").toLowerCase();
    const matching = allowedModels.value.filter(item => item.name && goal.includes(item.name.toLowerCase()));
    if (matching.length === 1 && !modelId.value) {
      modelId.value = matching[0].id;
      await nextTick();
      const matchingData = trainOptions.value.filter(item => item.name && goal.includes(item.name.toLowerCase()));
      if (matchingData.length === 1 && !dataId.value) dataId.value = matchingData[0].id;
    }
    const explicitEpochs = Number(goal.match(/(?:epochs?\s*=\s*(\d+)|(\d+)\s*轮)/)?.slice(1).find(Boolean));
    if (explicitEpochs >= 1 && explicitEpochs <= 100) epochs.value = explicitEpochs;
    if (/\bcuda\b|\bgpu\b/.test(goal)) device.value = "cuda";
  } catch (err) { if (scoped()) optionsError.value = errorMessage(err); }
}
async function list() {
  const { data } = await api.request<Flow[]>(path);
  if (scoped()) rows.value = data;
}
async function get(id: string) {
  const { data } = await api.request<Flow>(path + "/" + encodeURIComponent(id));
  return data;
}
async function selectFlow(id: string) {
  if (busy.value) return;
  busy.value = true; error.value = ""; showCancel.value = false;
  try {
    const data = await get(id);
    if (scoped()) { selected.value = data; creating.value = false; }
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
    await list();
  } catch (err) { if (scoped() && !busy.value) error.value = errorMessage(err); }
}
async function create() {
  if (busy.value || !model.value || !scoped()) return;
  if (!testId.value && !canPrepare.value) { error.value = "选择独立评估版本，或取得生成划分结果的权限。"; return; }
  busy.value = true; error.value = "";
  const modelChoice = model.value;
  try {
    const body = {
      key: requestKey, name: name.value.trim(), model_version_id: modelId.value,
      dataset_version_id: source.value === "local" ? dataId.value : null,
      evaluation_version_id: testId.value || null, clean: clean.value, service: service.value,
      device_kind: device.value, config: { epochs: epochs.value, batch_size: batch.value, learning_rate: learningRate.value, seed: seed.value },
      ...(source.value === "hf" ? { hf: { name: datasetName.value.trim(), task_type: modelChoice.task_type,
        repo_id: repo.value.trim(), file_path: file.value.trim(), revision: revision.value.trim() } } : {}),
    };
    const { data } = await api.request<Flow>(path, { method: "POST", body });
    if (scoped()) {
      selected.value = data; creating.value = false;
      requestKey = newKey();
      await list();
    }
  } catch (err) { if (scoped()) error.value = errorMessage(err); }
  finally { busy.value = false; }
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
    if (scoped()) { selected.value = data; showCancel.value = false; await list(); }
  } catch (err) { if (scoped()) error.value = errorMessage(err); }
  finally { busy.value = false; }
}
function openRun(id?: string) { if (id && /^job_[a-f0-9]+$/.test(id)) navigate("/runs/" + id); }
function display(value: unknown) { return value == null ? "—" : typeof value === "object" ? JSON.stringify(value, null, 2) : String(value); }
async function duplicate() {
  const item = selected.value;
  const old = item?.plan;
  if (!old || !item || !canWrite.value) return;
  newPlan();
  name.value = (item.name + " · 副本").slice(0, 85);
  modelId.value = old.model_version_id;
  await nextTick();
  const dataVersion = old.dataset_version_id || item.context?.source_data_id || "";
  dataId.value = trainOptions.value.some(v => v.id === dataVersion) ? dataVersion : "";
  testId.value = old.evaluation_version_id || "";
  source.value = "local";
  const opts = old.config;
  device.value = old.device_kind; epochs.value = opts.epochs; batch.value = opts.batch_size;
  learningRate.value = opts.learning_rate; seed.value = opts.seed;
  clean.value = old.clean && canPrepare.value; service.value = old.service && canService.value;
}
function newPlan() { creating.value = true; selected.value = null; showCancel.value = false; error.value = ""; requestKey = newKey(); }
onMounted(() => {
  void options();
  if (props.initialFlow) {
    void selectFlow(props.initialFlow);
    void list().catch(err => { if (scoped()) error.value = errorMessage(err); });
  }
  else void refresh();
  refreshTimer = setInterval(refresh, 1800);
});
onUnmounted(() => { stopped = true; clearInterval(refreshTimer); });
</script>

<template>
  <section class="workflow" aria-label="实验工作流">
    <header class="wf-header">
      <h2>实验工作流</h2>
      <button type="button" class="quiet" :disabled="busy" @click="newPlan">新建计划</button>
    </header>
    <p v-if="error" role="alert" class="danger">{{ error }}</p>
    <label for="wf-history">我的实验</label>
    <select id="wf-history" :value="selected?.id || ''" :disabled="busy" @change="selectFlow(($event.target as HTMLSelectElement).value)">
      <option value="" disabled>选择实验</option>
      <option v-for="row in rows" :key="row.id" :value="row.id">{{ row.name }} · {{ actionLabel(row.status) }}</option>
    </select>

    <form v-if="creating && canWrite" class="wf-fields" aria-label="创建实验计划" @submit.prevent="create">
      <label class="wf-wide">实验名称或目标 <input v-model="name" required maxlength="85" placeholder="例如：对公开数据集训练分类器并评估" /></label>
      <label>基础模型版本
        <select v-model="modelId" required>
          <option value="" disabled>请选择</option>
          <option v-for="choice in allowedModels" :key="choice.id" :value="choice.id">{{ choice.name }} / {{ choice.version }}</option>
        </select>
      </label>
      <label>训练数据来源
        <select v-model="source">
          <option value="local">当前空间已导入版本</option>
          <option v-if="canPrepare" value="hf">公开 Hugging Face 文件</option>
        </select>
      </label>
      <label v-if="source === 'local'">训练数据版本
        <select v-model="dataId" required aria-label="训练数据版本">
          <option value="" disabled>请选择</option>
          <option v-for="choice in trainOptions" :key="choice.id" :value="choice.id">{{ choice.name }} / v{{ choice.number }}</option>
        </select>
      </label>
      <template v-else>
        <label>数据集名称 <input v-model="datasetName" required maxlength="100" /></label>
        <label>Hugging Face 仓库 <input v-model="repo" required placeholder="org/dataset" /></label>
        <label>固定提交 SHA <input v-model="revision" required pattern="[a-f0-9]{40}" maxlength="40" /></label>
        <label>仓库内文件路径 <input v-model="file" required maxlength="240" placeholder="data/train.csv" /></label>
      </template>
      <label>独立评估版本
        <select v-model="testId" :required="!canPrepare">
          <option value="" :disabled="!canPrepare">{{ canPrepare ? "自动划分独立测试集" : "请选择独立版本" }}</option>
          <option v-for="choice in testOptions" :key="choice.id" :value="choice.id">{{ choice.name }} / v{{ choice.number }}</option>
        </select>
      </label>
      <label>训练设备
        <select v-model="device">
          <option :disabled="model?.trainer_id === 'qwen-lora-v1'" value="cpu">CPU</option>
          <option value="cuda">CUDA</option>
        </select>
      </label>
      <label>训练轮次 <input v-model.number="epochs" type="number" min="1" max="100" required /></label>
      <label>批大小 <input v-model.number="batch" type="number" min="1" max="64" required /></label>
      <label>学习率 <input v-model.number="learningRate" type="number" min="0.000001" max="1" step="any" required /></label>
      <label>随机种子 <input v-model.number="seed" type="number" min="0" max="2147483647" required /></label>
      <div class="wf-wide wf-checks">
        <label v-if="canPrepare"><input v-model="clean" type="checkbox" /> 先生成清洗候选</label>
        <label v-if="canService"><input v-model="service" type="checkbox" /> 评估后请求启动内部推理</label>
      </div>
      <p v-if="optionsError" class="danger wf-wide" role="alert">{{ optionsError }}</p>
      <p v-else-if="!allowedModels.length" class="wf-wide">没有可用的训练模型版本，请先在模型管理中添加。</p>
      <p class="wf-wide">计划：准备数据 → 真实训练 → 独立评估{{ service ? " → 内部推理" : "" }} → 报告</p>
      <button class="action" :disabled="busy || !modelId" type="submit">创建实验计划</button>
    </form>
    <p v-else-if="creating">当前账号没有创建实验所需权限。</p>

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
        <button v-if="selected.plan && canWrite" class="quiet" :disabled="busy" @click="duplicate">复制配置新建</button>
        <button v-if="selected.context?.train_job_id" class="quiet" @click="openRun(selected.context.train_job_id)">打开训练任务</button>
        <button v-if="selected.context?.evaluate_job_id" class="quiet" @click="openRun(selected.context.evaluate_job_id)">打开评估任务</button>
        <button v-if="selected.context?.service_job_id" class="quiet" @click="openRun(selected.context.service_job_id)">打开推理任务</button>
        <button v-if="selected.status === 'failed' && selected.retries < 3" class="action" :disabled="busy || selected.restricted" @click="change('retry')">从失败步骤重试</button>
        <button v-if="activeSelection && selected.status !== 'failed' && !showCancel" class="quiet" :disabled="busy" @click="showCancel = true">取消工作流</button>
      </div>
      <div v-if="showCancel">
        <p>取消后不再推进；已经入队的任务保留，可在任务页面停止。</p>
        <button class="quiet danger" :disabled="busy" @click="change('cancel')">确认取消工作流</button>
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
.workflow h2,.workflow h3,.workflow h4 { margin:.55em 0; }
.workflow p { margin:.65em 0; }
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
