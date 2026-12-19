<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue";
import { api, ctx, toast } from "@/stores/app";
import { errorMessage } from "@/api/client";

const emit = defineEmits<{ locate: [seq: number]; show: [] }>();
const base = `/workspaces/${ctx.workspace!.id}`;
const job = ctx.data.item;
const controller = new AbortController();
const signal = controller.signal;
const dialog = ref<HTMLDialogElement>();
const connections = ref<{ id: string; name: string; model: string }[]>([]);
const connection = ref(""), seqs = ref<number[]>([]);
const preview = ref<any>(), request = ref<any>();
const previewRows = computed<{seq: number; text: string}[]>(() => {
  if (!preview.value) return [];
  try { return JSON.parse(preview.value.preview.text).logs || []; }
  catch { return []; }
});
const message = ref(""), busy = ref(false), pollError = ref("");
const pending = computed(() => ["queued", "running"].includes(request.value?.status));
const showing = computed(() => !!request.value);
let timer: ReturnType<typeof setTimeout>;

async function open(numbers: number[]) {
  if (busy.value || !numbers.length) return;
  seqs.value = [...numbers];
  message.value = "";
  preview.value = null;
  connections.value = [];
  busy.value = true;
  dialog.value?.showModal();
  try {
    const { data } = await api.request(`${base}/assistant-options`, { signal });
    const policy = data.policy;
    if (!policy.enabled || !["configuration", "logs"].every(scope => policy.scopes.includes(scope))) {
      message.value = "空间尚未授权发送训练配置和运行日志。可继续使用本地诊断。";
      return;
    }
    connections.value = data.connections.filter((item: any) => policy.connection_ids.includes(item.id) && item.capabilities.includes("text"));
    connection.value = connections.value[0]?.id || "";
    if (!connection.value) message.value = "当前空间没有可用的文本模型连接。";
  } catch (error) {
    message.value = errorMessage(error);
  } finally { busy.value = false; }
}
async function prepare() {
  if (busy.value || !connection.value) return;
  busy.value = true;
  message.value = "";
  try {
    const body = { purpose: "logs", source_id: job.id, execution_id: job.execution.id,
      log_seqs: seqs.value, connection_id: connection.value };
    const { data } = await api.request(`${base}/assistant-requests`, { method: "POST", body, signal });
    preview.value = data;
  } catch (error) { message.value = errorMessage(error); }
  finally { busy.value = false; }
}
async function close() {
  if (busy.value) return;
  if (preview.value) {
    busy.value = true;
    try {
      await api.request(`${base}/assistant-requests/${preview.value.id}/cancel`, { method: "POST", signal });
    } catch (error) {
      // 取消失败时仍允许退出，未确认的预览不会自动执行。
      toast(`未能取消预览，请在智能辅助中核对请求状态。${errorMessage(error)}`);
    } finally { busy.value = false; }
  }
  preview.value = null;
  dialog.value?.close();
}
async function confirmPreview() {
  if (busy.value || !preview.value) return;
  busy.value = true;
  try {
    const { id, input_digest } = preview.value;
    const { data } = await api.request(`${base}/assistant-requests/${id}/confirm`,
      { method: "POST", body: { input_digest }, signal });
    request.value = data;
    preview.value = null;
    dialog.value?.close();
    emit("show");
    schedule();
  } catch (error) { message.value = errorMessage(error); }
  finally { busy.value = false; }
}
function schedule() {
  clearTimeout(timer);
  pollError.value = "";
  if (pending.value && !signal.aborted) timer = setTimeout(refresh, 2000);
}
async function refresh() {
  const id = request.value?.id;
  if (!id) return;
  try {
    const { data } = await api.request(`${base}/assistant-requests/${id}`, { signal });
    if (request.value?.id !== id) return;
    request.value = data;
    schedule();
  } catch (error) { pollError.value = errorMessage(error); }
}
function resetResult() {
  clearTimeout(timer);
  request.value = null;
  pollError.value = "";
}
onBeforeUnmount(() => { clearTimeout(timer); controller.abort(); });
defineExpose({ open, showing, resetResult });
</script>

<template>
  <dialog ref="dialog" class="log-dialog" aria-labelledby="log-assistant-title" @cancel.prevent="close">
    <div class="log-header"><h2 id="log-assistant-title">智能解释 · {{ preview ? "脱敏预览" : "选择模型" }}</h2></div>
    <div class="log-analysis">
      <template v-if="preview">
        <strong>{{ preview.preview.connection.name }} · {{ preview.preview.connection.model }}</strong>
        <p>确认后将发送下列训练配置和日志，可能产生模型调用费用。</p>
        <h3>已选日志 · {{ seqs.length }} 行</h3>
        <div class="log-preview-rows">
          <div v-for="row in previewRows" :key="row.seq"><strong>#{{ row.seq }}</strong><span>{{ row.text }}</span></div>
        </div>
        <details><summary>完整脱敏输入与训练配置</summary><pre>{{ preview.preview.text }}</pre></details>
        <details><summary>系统提示词</summary><pre>{{ preview.preview.system }}</pre></details>
      </template>
      <template v-else-if="connections.length">
        <label>模型连接
          <select class="select" v-model="connection" :disabled="busy">
            <option v-for="c in connections" :key="c.id" :value="c.id">{{ c.name }} · {{ c.model }}</option>
          </select>
        </label>
        <h3>已选 {{ seqs.length }} 行</h3><p>{{ seqs.map(n => `#${n}`).join("、") }}</p>
      </template>
      <p v-if="busy" role="status">正在处理…</p>
      <p class="error" role="alert" v-if="message">{{ message }}</p>
    </div>
    <div class="log-footer">
      <button class="btn btn-secondary" :disabled="busy" @click="close">取消</button>
      <button v-if="preview" class="btn btn-primary" :disabled="busy" @click="confirmPreview">确认发送</button>
      <button v-else-if="connections.length" class="btn btn-primary" :disabled="busy" @click="prepare">生成脱敏预览</button>
    </div>
  </dialog>
  <template v-if="request">
    <div class="log-header"><h2>智能解释</h2><button class="log-link" @click="resetResult">返回本地诊断</button></div>
    <div class="log-analysis" aria-live="polite">
      <template v-if="pollError"><p class="error">{{ pollError }}</p><button class="log-link" @click="refresh">重新获取</button></template>
      <p v-else-if="pending">{{ request.status === "queued" ? "等待模型处理" : "正在解释日志" }}</p>
      <template v-else-if="['succeeded','applied'].includes(request.status)">
        <p>{{ request.result.summary }}</p>
        <template v-for="(cause, i) in request.result.causes" :key="i">
          <h3>可能原因</h3><p>{{ cause.reason }}</p>
          <template v-if="cause.evidence.length"><h3>证据行</h3><div class="log-tags">
            <button v-for="seq in cause.evidence" :key="seq" @click="emit('locate', seq)"># {{ seq }}</button>
          </div></template>
          <h3>排查建议</h3><ol><li v-for="step in cause.steps" :key="step">{{ step }}</li></ol>
        </template>
      </template>
      <p v-else class="error">{{ request.status === "cancelled" ? "请求已取消" : request.error?.message || "智能解释失败，请查看请求详情" }}</p>
      <a class="log-link" :href="`#/assistants/${request.id}`">{{ request.result?.suggestions?.length ? "查看参数建议与采纳选项" : "查看请求详情" }}</a>
    </div>
  </template>
</template>
