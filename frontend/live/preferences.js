import { NAV_GROUPS } from "./ui/ui.js?v=stage22a-sample-scroll-2";
const KEY = "model-platform-live-preferences";
const THEMES = new Set(["light", "dark", "system"]);
export const normalizeTheme = value => THEMES.has(value) ? value : "light";
export function loadPreferences(storage) {
  let saved = {};
  try { saved = JSON.parse(storage.getItem(KEY)) || {}; } catch { /* 偏好损坏时恢复默认值。 */ }
  return { navOpen: Object.fromEntries(NAV_GROUPS.map(group => [group.id, saved.navOpen?.[group.id] !== false])),
    sidebarCollapsed: saved.sidebarCollapsed === true, sidebarScroll: Math.max(0, Number(saved.sidebarScroll) || 0),
    workspaceId: typeof saved.workspaceId === "string" ? saved.workspaceId : "", theme: normalizeTheme(saved.theme) };
}
export function savePreferences(storage, ui) {
  const value = { navOpen: ui.navOpen, sidebarCollapsed: !!ui.sidebarCollapsed, sidebarScroll: ui.sidebarScroll, workspaceId: ui.workspaceId, theme: normalizeTheme(ui.theme) };
  try { storage.setItem(KEY, JSON.stringify(value)); } catch { /* 不可写的浏览器存储不影响业务操作。 */ }
}

export function resolveTheme(theme, win = typeof window !== "undefined" ? window : null) {
  const value = normalizeTheme(theme);
  if (value !== "system") return value;
  return win && typeof win.matchMedia === "function" && win.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function applyTheme(theme, doc = typeof document !== "undefined" ? document : null, win = typeof window !== "undefined" ? window : null) {
  const mode = normalizeTheme(theme), value = resolveTheme(mode, win);
  if (doc) {
    doc.documentElement.dataset.theme = value;
    doc.documentElement.dataset.themeMode = mode;
  }
  return value;
}

export function isDarkTheme(doc = typeof document !== "undefined" ? document : null) {
  return !!doc && doc.documentElement.dataset.theme === "dark" &&
    !doc.documentElement.classList.contains("auth-route");
}

export function cssVar(name, fallback) {
  if (typeof document === "undefined" || typeof getComputedStyle !== "function") return fallback;
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}
