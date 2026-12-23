<script setup lang="ts">
import { computed } from "vue";
import { ADMIN_NAV, escapeHtml, icon, NAV_GROUPS } from "@live/ui/ui.js";
import { ctx, toggleTheme } from "@/stores/app";

const props = defineProps<{
  title: string;
  hasCustomBreadcrumb?: boolean;
  assistantPage?: boolean;
}>();

const activePath = computed(() => (ctx.path === "/train/new" ? "/projects" : ctx.path || "/home"));
const isAdmin = computed(() => Boolean(ctx.session?.user?.is_admin));
const userName = computed(() => ctx.session?.user?.display_name || "用户");
const userInitial = computed(() => userName.value.slice(0, 1) || "用");
const platformName = computed(() => ctx.platform?.platform_name || "模训平台");
const themeIcon = computed(() => ({ light: "sun", dark: "moon", system: "contrast" })[ctx.ui.theme] || "sun");
const themeLabel = computed(() => ({ light: "浅色模式", dark: "深色模式", system: "跟随系统" })[ctx.ui.theme] || "浅色模式");
const themeTitle = computed(() => `${themeLabel.value}，点击切换主题`);

function isGroupActive(children: string[][]) {
  return children.some(([, href]) => activePath.value === href || activePath.value.startsWith(`${href}/`));
}

function isLinkActive(href: string) {
  return activePath.value === href || activePath.value.startsWith(`${href}/`);
}
</script>

<template>
  <div
    id="shell"
    class="app-shell"
    :class="{ 'sidebar-collapsed': ctx.ui.sidebarCollapsed, 'menu-open': ctx.ui.menuOpen, 'assistant-page-shell': assistantPage }"
    :inert="Boolean(ctx.ui.modal)"
  >
    <header class="topbar">
      <div class="topbar-left">
        <button v-if="!assistantPage" class="icon-button mobile-menu" aria-label="打开菜单" data-action="open-menu" v-html="icon('menu')" />
        <a class="console-brand" href="#/home">
          <span class="brand-mark" v-html="icon('models', 22)" />
          <strong>{{ platformName }}</strong>
        </a>
        <span class="product-name">AI 开发控制台</span>
        <button
          type="button"
          class="icon-button topbar-theme"
          :aria-label="themeTitle"
          :title="themeTitle"
          :data-theme-mode="ctx.ui.theme"
          @click="toggleTheme"
          v-html="icon(themeIcon, 17)"
        />
      </div>
      <div class="topbar-right">
        <select
          class="select live-workspace-select"
          data-workspace-select
          aria-label="当前工作空间"
          :value="ctx.ui.workspaceId"
        >
          <option v-if="!ctx.workspaces.length" value="">暂无工作空间</option>
          <option v-for="space in ctx.workspaces" :key="space.id" :value="space.id">{{ space.name }}</option>
        </select>
        <slot name="assistant-action" />
        <span class="topbar-user">{{ userName }}</span>
        <span class="avatar avatar-small">{{ userInitial }}</span>
        <button
          type="button"
          class="icon-button topbar-logout"
          title="退出登录"
          aria-label="退出登录"
          data-action="logout"
        >退出登录</button>
      </div>
    </header>

    <div v-if="!assistantPage" class="sidebar-overlay" data-action="close-menu" />

    <aside v-if="!assistantPage" class="sidebar" aria-label="主导航">
      <div class="nav-product">
        <strong>模型开发</strong>
        <button
          class="icon-button desktop-collapse"
          title="展开或收起侧栏"
          aria-label="展开或收起侧栏"
          :aria-expanded="!ctx.ui.sidebarCollapsed"
          data-action="collapse-sidebar"
          v-html="icon('menu', 17)"
        />
        <button class="icon-button mobile-close" aria-label="关闭菜单" data-action="close-menu" v-html="icon('close')" />
      </div>

      <nav class="sidebar-nav">
        <div
          v-for="group in NAV_GROUPS"
          :key="group.id"
          class="nav-section"
          :class="{ open: ctx.ui.navOpen[group.id] !== false }"
        >
          <button
            type="button"
            class="nav-parent"
            :class="{ current: isGroupActive(group.children) }"
            data-action="toggle-nav"
            :data-group="group.id"
            :aria-expanded="ctx.ui.navOpen[group.id] !== false"
            :aria-label="group.label"
            :title="group.label"
            v-html="`${icon(group.icon)}<span class=&quot;nav-label&quot;>${escapeHtml(group.label)}</span>${icon('chevron', 14)}`"
          />
          <div class="nav-children">
            <a
              v-for="[label, href] in group.children"
              :key="href"
              class="nav-child"
              :class="{ active: isLinkActive(href) }"
              :href="`#${href}`"
              :aria-current="activePath === href ? 'page' : undefined"
            >
              {{ label }}
            </a>
          </div>
        </div>

        <template v-if="isAdmin">
          <div class="nav-divider"><span>管理端</span></div>
          <a
            v-for="[label, href, symbol] in ADMIN_NAV"
            :key="href"
            class="nav-link"
            :class="{ active: activePath === href }"
            :href="`#${href}`"
            :aria-current="activePath === href ? 'page' : undefined"
            :title="label"
            v-html="`${icon(symbol)}<span class=&quot;nav-label&quot;>${escapeHtml(label)}</span>`"
          />
        </template>
      </nav>

      <a
        class="sidebar-bottom"
        href="#/space"
        title="用户空间"
        v-html="`${icon('users', 17)}<span class=&quot;nav-label&quot;>用户空间</span>`"
      />
    </aside>

    <main class="main-area">
      <div class="content">
        <nav v-if="!hasCustomBreadcrumb" class="console-crumb" aria-label="面包屑">
          <a href="#/home">研发空间</a>
          <span aria-hidden="true">/</span>
          <span aria-current="page">{{ props.title }}</span>
        </nav>
        <slot />
      </div>
    </main>
  </div>
</template>

<style scoped>
.assistant-page-shell .main-area { margin-left:0; }
</style>
