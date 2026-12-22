<script setup lang="ts">
import { computed } from "vue";
import { modelRecipient, sameModelDestination } from "@live/agent-model.js";

type Destination = { endpoint: string; model: string };
type Connection = Destination & { id: string; name: string };
const props = defineProps<{
  connections: Connection[]; model?: string; pinned?: Destination; disabled?: boolean; loading?: boolean;
}>();
const emit = defineEmits<{ choose: [id: string] }>();
const pinnedValue = ":pinned";
const target = computed(() => props.pinned || props.connections.find(item => item.id === props.model));
const recipient = computed(() => modelRecipient(target.value?.endpoint));
const pinnedConnection = computed(() => props.connections.find(item => sameModelDestination(item, props.pinned)));
const alternatives = computed(() => props.connections.filter(item => !sameModelDestination(item, props.pinned)));
const modelText = (item: Connection) => item.name + " · " + item.model;

function choose(event: Event) {
  const select = event.target as HTMLSelectElement;
  const id = select.value;
  // This choice opens a fresh draft, not a change to the open conversation's binding.
  if (props.pinned) select.value = pinnedValue;
  if (!props.disabled && !props.loading && id !== pinnedValue) emit("choose", id);
}
</script>

<template>
  <div class="model-picker">
    <div class="model-select">
      <select :value="pinned ? pinnedValue : model || ''" :disabled="disabled || loading || !connections.length || Boolean(pinned && !alternatives.length)"
        :aria-label="pinned ? '当前会话模型；换模型开启新对话' : '选择模型'" @change="choose">
        <option v-if="pinned" :value="pinnedValue">{{ pinnedConnection ? modelText(pinnedConnection) : pinned.model }} · 当前会话</option>
        <option v-else value="">{{ loading ? '读取模型…' : '未选择模型' }}</option>
        <optgroup v-if="pinned && alternatives.length" label="换模型 · 新对话">
          <option v-for="item in alternatives" :key="item.id" :value="item.id">{{ modelText(item) }}</option>
        </optgroup>
        <option v-for="item in pinned ? [] : alternatives" :key="item.id" :value="item.id">{{ modelText(item) }}</option>
      </select>
      <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m4.5 6.5 3.5 3.5 3.5-3.5"/></svg>
    </div>
    <span v-if="target" class="model-recipient" :title="`发送至 ${recipient}：本次消息和有限工具结果，写操作仍需批准。请勿输入密钥。`">
      <span>外发至 </span>{{ recipient }}
    </span>
    <span v-else-if="!loading" class="model-recipient">未选择时不发送</span>
  </div>
</template>

<style scoped>
.model-picker { display:flex; align-items:center; flex-wrap:wrap; gap:2px 8px; max-width:100%; min-width:0; }
.model-select { display:grid; align-items:center; max-width:100%; min-width:0; }
.model-select select { grid-area:1/1; appearance:none; box-sizing:border-box; min-width:0; max-width:100%; width:max-content;
  height:32px; border:1px solid transparent; border-radius:8px; padding:0 26px 0 8px; background:#f3f4f6;
  color:#363843; text-overflow:ellipsis; font:inherit; font-size:12px; cursor:pointer; }
.model-select select:hover:not(:disabled) { background:#eaecf0; }
.model-select select:focus-visible { outline:2px solid #54658b; outline-offset:1px; }
.model-select select:disabled { cursor:default; opacity:.66; }
.model-select svg { grid-area:1/1; justify-self:end; pointer-events:none; margin-right:8px; width:13px; height:13px;
  fill:none; stroke:#595e6d; stroke-width:1.4; stroke-linecap:round; stroke-linejoin:round; }
.model-recipient { font-size:11px; color:#565b68; min-width:0; padding-left:3px; white-space:nowrap;
  overflow:hidden; text-overflow:ellipsis; }
@media (max-width:550px) { .model-select select { height:40px; } }
</style>
