<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { pageTitle } from "@live/components.js";
import { bootstrapApp, ctx, renderTick } from "@/stores/app";
import AppShell from "@/components/AppShell.vue";
import AuthView from "@/components/AuthView.vue";
import ModalHost from "@/components/ModalHost.vue";
import ToastHost from "@/components/ToastHost.vue";
import WorkspaceContent from "@/views/WorkspaceContent.vue";
import LegacyExperiments from "@/views/LegacyExperiments.vue";
import TrainingAgent from "@/components/TrainingAgent.vue";
import { agentPage, assistantView } from "@live/agent-page.js";

const hasCustomBreadcrumb = ref(false);
const trainingAgent = ref<InstanceType<typeof TrainingAgent> | null>(null);
const assistantOpen = ref(false);
const archives = computed(() => ctx.path === "/experiments/archive");
const title = computed(() => archives.value ? "既有实验档案" : ctx.path === agentPage ? "训练助手" : pageTitle(ctx.path || "/home"));
const agentView = computed(() => assistantView(ctx.path, Boolean(ctx.session), Boolean(ctx.workspace), ctx.access.actions));
const showAssistantAction = computed(() => Boolean(ctx.session && ctx.workspace && ctx.access.actions.includes("assistants.use")) && ctx.path !== agentPage && !archives.value);

watch(() => Boolean(ctx.session), active => {
  if (typeof document !== "undefined") document.documentElement.classList.toggle("auth-route", !active);
}, { immediate: true });

function toggleAssistant() {
  trainingAgent.value?.togglePanel();
}

watch(
  [() => ctx.session, () => ctx.setup.initialized, title, renderTick],
  () => {
    if (!ctx.session) {
      document.title = `${ctx.setup.initialized ? "登录" : "首次设置"} · 模训平台`;
      return;
    }
    const heading = document.querySelector(".page-heading h1")?.textContent;
    document.title = `${heading || title.value || "工作台"} · 模训平台`;
  },
  { flush: "post" }
);

onMounted(() => {
  bootstrapApp();
});
</script>

<template>
  <AuthView v-if="!ctx.session" />
  <AppShell v-else :title="title" :has-custom-breadcrumb="!archives && ctx.path !== agentPage && hasCustomBreadcrumb" :assistant-page="ctx.path === agentPage">
    <template #assistant-action>
      <button v-if="showAssistantAction" type="button" class="icon-button topbar-assistant"
        :aria-expanded="assistantOpen" :aria-label="assistantOpen ? '关闭训练助手' : '打开训练助手'"
        :title="assistantOpen ? '关闭训练助手' : '打开训练助手'" aria-controls="training-assistant-panel" @click="toggleAssistant">
        <svg class="topbar-assistant-icon" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M4 3.5h16a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H10L5 22v-3.5H4a2 2 0 0 1-2-2v-11a2 2 0 0 1 2-2Z"/>
          <path d="M6 11h3l2-4 2 8 2-4h3" stroke-linejoin="round"/>
        </svg>
        <span class="topbar-assistant-label">训练助手</span>
      </button>
    </template>
    <div v-if="archives && ctx.loading" class="live-loading" role="status">正在加载…</div>
    <div v-else-if="archives && ctx.error" class="notice notice-danger" role="alert">{{ ctx.error }}</div>
    <div v-else-if="archives && (!ctx.workspace || !ctx.access.actions.includes('assistants.use'))" class="empty-state"><h1>当前账号无法查看实验档案</h1><a href="#/home">返回工作台</a></div>
    <LegacyExperiments v-else-if="archives" :key="[ctx.session.user.id, ctx.workspace?.id].join(':')" />
    <WorkspaceContent v-else-if="ctx.path !== agentPage" @breadcrumb="hasCustomBreadcrumb = $event" />
    <div v-else-if="ctx.loading" class="live-loading" role="status">正在加载训练助手…</div>
    <div v-else-if="ctx.error" class="notice notice-danger" role="alert">{{ ctx.error }}</div>
    <div v-else-if="agentView === 'no-workspace'" class="empty-state"><h1>请选择工作空间</h1><a class="row-link" href="#/space">打开用户空间</a></div>
    <div v-else-if="agentView === 'forbidden'" class="empty-state"><h1>没有使用训练助手的权限</h1><a class="row-link" href="#/home">返回工作台</a></div>
    <TrainingAgent v-if="!archives && ctx.session && ctx.workspace && ctx.access.actions.includes('assistants.use')" ref="trainingAgent"
      :concealed="ctx.path === agentPage && (ctx.loading || Boolean(ctx.error) || agentView !== 'full')"
      :full-page="ctx.path === agentPage"
      @open-change="assistantOpen = $event"
      :key="[ctx.session.user.id, ctx.workspace.id, ...ctx.access.actions.slice().sort()].join(':')" />
  </AppShell>
  <ModalHost />
  <ToastHost />
</template>
