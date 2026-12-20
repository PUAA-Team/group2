<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { ctx, toast } from "@/stores/app";
import { diagnoseLogs, filterLogs, highlight, logRows } from "@live/training-logs.js";
import LogAssistant from "./LogAssistant.vue";

type Row = { seq: number; time: string; level: string; text: string };
const job = computed(() => ctx.data.item);
const allowed = computed(() => ctx.access.actions.includes("assistants.use"));
const rows = computed<Row[]>(() => logRows(ctx.data.events || []));
const position = ref<number | null>(null);
const playing = ref(false);
const shown = computed(() => position.value === null ? rows.value : rows.value.slice(0, position.value));
const query = ref(ctx.params.get("log_q") || ""), level = ref("");
const filtered = computed<Row[]>(() => filterLogs(shown.value, level.value, query.value));
const selection = ref(new Set<number>());
const selectedHere = computed(() => filtered.value.filter(row => selection.value.has(row.seq)).length);
const selected = computed(() => shown.value.filter(row => selection.value.has(row.seq)));
const follow = ref(true), wide = ref(false), target = ref(0);
const list = ref<HTMLElement>(), side = ref<HTMLElement>();
const assistant = ref<InstanceType<typeof LogAssistant>>();
const errors = computed(() => shown.value.filter(row => row.level === "ERROR"));
const diagnosis = computed(() => diagnoseLogs(shown.value, position.value === null ? job.value : { status: "running",
  device_kind: job.value.device_kind, config: job.value.config }));
const download = computed(() => `/api/v1/workspaces/${ctx.workspace?.id}/jobs/${job.value.id}/logs`);
let timer: ReturnType<typeof setInterval> | undefined;

function pause() {
  clearInterval(timer);
  playing.value = false;
}
function latest() {
  pause();
  position.value = null;
  follow.value = true;
  nextTick(scrollEnd);
}
function replay() {
  if (playing.value) return pause();
  if (position.value === null) {
    selection.value.clear();
    target.value = 0;
    position.value = 1;
    follow.value = true;
    assistant.value?.resetResult();
  }
  playing.value = true;
  timer = setInterval(() => {
    if (position.value === null || position.value + 1 >= rows.value.length) latest();
    else position.value++;
  }, 800);
}
onBeforeUnmount(pause);
function scrollEnd() {
  if (list.value && follow.value) list.value.scrollTop = list.value.scrollHeight;
}
watch([() => shown.value.length, follow], scrollEnd, { flush: "post", immediate: true });
watch(list, scrollEnd, { flush: "post" });
watch([query, level], () => {
  target.value = 0;
  follow.value = false;
  if (list.value) list.value.scrollTop = 0;
}, { flush: "sync" });
function onScroll() {
  const el = list.value;
  if (el && el.scrollHeight - el.scrollTop - el.clientHeight > 8) follow.value = false;
}
function toggle(seq: number, event: Event) {
  if (selection.value.has(seq)) selection.value.delete(seq);
  else if (selection.value.size < 50) selection.value.add(seq);
  else {
    (event.target as HTMLInputElement).checked = false;
    toast("一次最多选择 50 条日志");
  }
}
function toggleAll(event: Event) {
  const all = filtered.value.length === selectedHere.value;
  if (!all && selection.value.size + filtered.value.length - selectedHere.value > 50) {
    const input = event.target as HTMLInputElement;
    input.checked = false;
    input.indeterminate = selectedHere.value > 0;
    toast("一次最多选择 50 条日志，请先缩小筛选范围");
    return;
  }
  for (const row of filtered.value) {
    if (all) selection.value.delete(row.seq);
    else selection.value.add(row.seq);
  }
}
async function locate(seq: number) {
  pause();
  if (!shown.value.some(row => row.seq === seq)) position.value = null;
  query.value = level.value = "";
  follow.value = false;
  target.value = seq;
  await nextTick();
  list.value?.querySelector(`[data-seq="${seq}"]`)?.scrollIntoView({ block: "center" });
}
function nextError() {
  const row = errors.value.find(row => row.seq > target.value) || errors.value[0];
  if (row) locate(row.seq);
}
function showSide() {
  wide.value = false;
  nextTick(() => side.value?.scrollIntoView({ block: "nearest" }));
}
function explain(related = false) {
  pause();
  const seqs = related ? diagnosis.value.evidence : (selected.value.length ? selected.value : filtered.value.slice(-50)).map(r => r.seq);
  if (!related && !selected.value.length && filtered.value.length > 50) toast("已选取筛选结果中最新的 50 条日志");
  wide.value = false;
  assistant.value?.open(seqs);
}
</script>

<template>
  <section class="training-logs" aria-label="训练日志">
    <div class="log-tools">
      <div class="log-actions">
        <input v-model="query" type="search" class="input" aria-label="搜索日志" placeholder="搜索日志内容或行号">
        <select v-model="level" class="select" aria-label="按日志级别筛选">
          <option value="">全部级别</option><option>INFO</option><option>WARN</option><option>ERROR</option>
        </select>
      </div>
      <div class="log-actions">
        <button class="btn btn-secondary" :disabled="rows.length < 2" @click="replay">{{ playing ? "暂停回放" : position === null ? "回放日志" : "继续回放" }}</button>
        <button class="btn btn-secondary" :disabled="!errors.length" @click="nextError">定位错误</button>
        <a class="btn btn-secondary" :href="download" download>下载日志</a>
        <button v-if="allowed" class="btn btn-primary" :disabled="!selection.size && !filtered.length" @click="explain()">
          {{ selection.size ? `解释所选 (${selection.size})` : "智能解释" }}
        </button>
      </div>
    </div>
    <section class="log-work" :class="{ wide }">
      <div class="log-console">
        <div class="log-header">
          <div class="log-actions counters">
            <button v-for="(label, code) in { '': '全部', WARN: '警告', ERROR: '错误' }" :key="code"
              :aria-pressed="level === code" :class="code" @click="level = code">
              {{ label }} {{ code ? shown.filter(row => row.level === code).length : shown.length }}
            </button>
          </div>
          <button class="log-link expand" @click="wide = !wide">{{ wide ? "显示诊断" : "展开日志" }}</button>
          <button class="log-link jump" @click="showSide">查看诊断</button>
        </div>
        <div class="log-grid log-labels">
          <input type="checkbox" aria-label="选择全部筛选结果" :disabled="!filtered.length"
            :checked="!!filtered.length && selectedHere === filtered.length" :indeterminate="selectedHere > 0 && selectedHere < filtered.length"
            @change="toggleAll">
          <span>行号</span><span>时间</span><span>级别</span><span>日志内容</span>
        </div>
        <div ref="list" class="log-list" tabindex="0" role="region" aria-label="运行日志" @scroll="onScroll">
          <div v-for="row in filtered" :key="row.seq" class="log-grid log-entry" :data-seq="row.seq"
            :class="[row.level, { selected: selection.has(row.seq), target: target === row.seq }]">
            <input type="checkbox" :aria-label="`选择第 ${row.seq} 行`" :checked="selection.has(row.seq)" @change="toggle(row.seq, $event)">
            <span class="log-index">{{ row.seq }}</span><time>{{ row.time }}</time><strong>{{ row.level }}</strong>
            <span class="log-message"><template v-for="(part, n) in highlight(row.text, query)" :key="n"><mark v-if="n % 2">{{ part }}</mark><template v-else>{{ part }}</template></template></span>
          </div>
          <div v-if="!filtered.length" class="log-empty">{{ rows.length ? "没有匹配的日志" : "暂无运行日志" }}
            <button v-if="query || level" class="log-link" @click="query = level = ''">清除筛选</button>
          </div>
        </div>
        <div class="log-footer">
          <span v-if="selection.size">已选 {{ selection.size }} 行 <button class="log-link" @click="selection.clear()">清除选择</button></span>
          <span v-else>{{ position === null ? `显示 ${filtered.length} / ${rows.length} 行` : `回放 ${position} / ${rows.length}` }}</span>
          <div class="log-actions">
            <label><input v-model="follow" type="checkbox">跟随最新</label>
            <button class="log-link" @click="latest">最新</button>
          </div>
        </div>
      </div>
      <aside ref="side" v-show="!wide" class="log-side">
        <LogAssistant v-if="allowed" ref="assistant" @locate="locate" @show="showSide" />
        <template v-if="!allowed || !assistant?.showing">
          <div class="log-header"><h2>日志诊断</h2><span>本地规则</span></div>
          <div class="log-analysis">
            <h2 :class="diagnosis.tone">{{ diagnosis.title }}</h2>
            <p>{{ diagnosis.detail }}</p>
            <template v-if="diagnosis.evidence.length">
              <h3>证据行</h3>
              <div class="log-tags"><button v-for="seq in diagnosis.evidence" :key="seq" @click="locate(seq)"># {{ seq }}</button></div>
            </template>
            <template v-if="diagnosis.steps.length">
              <h3>建议操作</h3><ol><li v-for="step in diagnosis.steps" :key="step">{{ step }}</li></ol>
            </template>
            <button v-if="allowed && diagnosis.evidence.length" class="btn btn-primary" @click="explain(true)">解释相关日志</button>
          </div>
        </template>
      </aside>
    </section>
  </section>
</template>

<style src="./training-logs.css"></style>
