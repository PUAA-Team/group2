import { errorMessage } from "./api.js?v=stage61-5";
import { rememberFocus } from "./focus-restore.js?v=stage61-5";
import { QUOTAS, options } from "./components.js?v=stage61-5";
import { addExamples, CSV_TEMPLATE, JSONL_TEMPLATE } from "./examples.js?v=stage61-5";
import { computeAction, saveCompute } from "./compute.js?v=stage61-5";
import { workflowAction, saveWorkflow, workflowModelChanged, workflowOutputModeChanged } from "./workflows.js?v=stage61-5";
import { pageAction, pageChanged, syncImport } from "./page-events.js?v=stage61-5";
import { captureDraft, ensureDraft, persistTraining, validateParamValue } from "./training-wizard.js?v=stage61-5";
import { persistImport } from "./dataset-import.js?v=stage61-5";
import { administrationAction, saveAdministration } from "./administration.js?v=stage61-5";
import { captureAnnotation, dataAction, saveAnnotation, saveDataWorkflow, syncProcessing } from "./data-actions.js?v=stage61-5";
import { assistantAction, saveAssistant } from "./assistant.js?v=stage61-5";
import { governanceAction, saveGovernance } from './governance.js?v=stage61-5';
import { parameterTemplateAction, saveParameterTemplate } from './parameter-templates.js?v=stage61-5';
import { projectAction, saveProject } from './projects.js?v=stage61-5';
import { keyAction, saveKey } from './key-management.js?v=stage61-5';
import { queryAction, saveQuery } from './query-controls.js?v=stage61-5';
import { syncMockNodeHint, syncResourceNodes } from './resource-options.js?v=stage61-5';
import { clampSelected, filterCommands, paletteCommands, paletteListHtml, searchPaletteItems, visiblePaletteItems } from "./command-palette.js?v=stage61-5";

function showError(selector, error) {
  const target = document.querySelector(selector);
  if (target) { target.textContent = typeof error === "string" ? error : errorMessage(error); target.hidden = false; target.scrollIntoView({ block: "nearest" }); }
}
// 自定义数值输入框输入过程实时校验的 inline 提示（stage 53-4）：只改提示
// 元素的显隐与文案，不导航、不改 URL、不动输入框里的值；提示元素不存在
// 时静默跳过；空值不提示（清空由防抖分支按回落默认处理，不提示）。
function syncInlineHint(selector, message) {
  const hint = document.querySelector(selector);
  if (!hint) return;
  hint.textContent = message || "";
  hint.hidden = !message;
}
function policy(form) {
  return { allow_actions: form.getAll("allow_actions"), deny_actions: form.getAll("deny_actions"), quota: Object.fromEntries(
    QUOTAS.filter(([key]) => String(form.get(key) || "").trim() !== "").map(([key]) => [key, Number(form.get(key))])) };
}
function template(task) {
  if (task === "image_classification") { const anchor = document.createElement("a"); anchor.href = "/api/v1/dataset-templates/image-classification"; anchor.download = "image-template.zip"; anchor.click(); return; }
  const sft = task === "llm_sft";
  const url = URL.createObjectURL(new Blob([sft ? JSONL_TEMPLATE : CSV_TEMPLATE], { type: "text/plain;charset=utf-8" }));
  const anchor = document.createElement("a"); anchor.href = url; anchor.download = sft ? "instruction-template.jsonl" : "classification-template.csv"; anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function installEvents({ api, ctx, load, render, persist, navigate, toast, openModal, closeModal }) {
  let busy = false;
  // 命令面板搜索直达的防抖定时器与在途请求（stage 57-6）：新输入先取消旧请求，
  // 避免慢响应覆盖新查询的结果；面板关闭或查询变化后，旧响应直接丢弃。
  let paletteSearchTimer = null;
  let paletteSearchController = null;
  function changedQuery(changes) {
    const [path, query] = location.hash.slice(1).split("?");
    const params = new URLSearchParams(query);
    Object.entries(changes).forEach(([key, value]) => value ? params.set(key, String(value)) : params.delete(key));
    navigate(path + (params.size ? `?${params}` : ""));
  }
  // 点击动作分发表：先按顺序试各功能模块的动作处理器，命中即停；
  // 再查单动作路由表。新增动作只需在表里加一行，不改分发逻辑。
  const clickPipeline = [
    deps => pageAction(deps.action, deps.ctx, deps.api, deps.render),
    deps => projectAction(deps.action, { ctx: deps.ctx, openModal: deps.openModal }),
    deps => keyAction(deps.action, deps.id, { ctx: deps.ctx, openModal: deps.openModal, toast: deps.toast }),
    deps => queryAction(deps.action, { ctx: deps.ctx, openModal: deps.openModal, navigate: deps.navigate }),
    deps => parameterTemplateAction(deps.action, deps.id, { api: deps.api, ctx: deps.ctx, openModal: deps.openModal, render: deps.render, toast: deps.toast, form: deps.button.form }),
    deps => dataAction(deps.action, deps.id, { api: deps.api, ctx: deps.ctx, openModal: deps.openModal, load: deps.load, toast: deps.toast }),
    deps => assistantAction(deps.action, deps.id, { api: deps.api, ctx: deps.ctx, openModal: deps.openModal, load: deps.load, toast: deps.toast, form: deps.button.form }),
    // admin-test-connection：调用前后禁用/恢复按钮，避免重复测试。
    async deps => {
      if (deps.action !== "admin-test-connection") return false;
      const caption = deps.button.textContent;
      deps.button.disabled = true; deps.button.textContent = "正在测试…";
      try { await administrationAction(deps.action, deps.id, { api: deps.api, ctx: deps.ctx, openModal: deps.openModal, render: deps.render, load: deps.load, toast: deps.toast }); }
      finally { if (deps.button.isConnected) { deps.button.disabled = false; deps.button.textContent = caption; } }
      return true;
    },
    deps => administrationAction(deps.action, deps.id, { api: deps.api, ctx: deps.ctx, openModal: deps.openModal, render: deps.render, load: deps.load, toast: deps.toast }),
    deps => computeAction(deps.action, deps.id, { api: deps.api, ctx: deps.ctx, openModal: deps.openModal, toast: deps.toast, load: deps.load }),
    deps => governanceAction(deps.action, deps.id, { api: deps.api, ctx: deps.ctx, openModal: deps.openModal }),
    deps => workflowAction(deps.action, deps.id, { api: deps.api, ctx: deps.ctx, openModal: deps.openModal, toast: deps.toast, load: deps.load, render: deps.render, navigate: deps.navigate }),
  ];
  const clickActions = new Map([
    ["toggle-password", deps => { const field = document.getElementById("live-password"); field.type = field.type === "password" ? "text" : "password"; deps.button.setAttribute("aria-label", field.type === "text" ? "隐藏密码" : "显示密码"); }],
    ["toggle-nav", deps => { deps.ctx.ui.navOpen[deps.group] = !deps.ctx.ui.navOpen[deps.group]; deps.render(); deps.persist(); }],
    ["collapse-sidebar", deps => { deps.ctx.ui.sidebarCollapsed = !deps.ctx.ui.sidebarCollapsed; deps.render(); deps.persist(); }],
    ["open-menu", deps => { deps.ctx.ui.menuOpen = true; document.getElementById("shell")?.classList.toggle("menu-open", true); }],
    ["close-menu", deps => { deps.ctx.ui.menuOpen = false; document.getElementById("shell")?.classList.toggle("menu-open", false); }],
    ["logout", async deps => { await deps.api.request("/auth/logout", { method: "POST" }); deps.api.csrf = ""; deps.ctx.session = null; deps.ctx.ui.modal = null; deps.ctx.resourceConnection = null; deps.ctx.generatedKey = null; deps.ctx.generatedInvite = null; deps.ctx.pendingCall = null; deps.ctx.callResult = null; deps.ctx.wizard = null; deps.ctx.importDraft = null; deps.ctx.annotationDrafts = null; deps.ctx.dataChoices = null; deps.ctx.assistantOptions = null; deps.navigate("/login"); }],
    ["refresh", deps => deps.load()],
    ["open-command-palette", deps => { if (deps.ctx.session && !deps.ctx.ui.modal) deps.openModal("command-palette"); }],
    ["command-palette-run", deps => { deps.closeModal(); deps.navigate(deps.id); }],
    ["go", deps => deps.navigate(deps.id)],
    ["modal", deps => deps.openModal(deps.id, ["model-version", "model-upload", "dataset-version"].includes(deps.id) ? deps.ctx.data.item : undefined)],
    ["close-modal", deps => deps.closeModal()],
    ["edit-asset", deps => deps.openModal("asset-edit", deps.ctx.data.item || deps.ctx.data.data.find(item => item.id === deps.id))],
    ["edit-group", deps => deps.openModal("group-edit", deps.ctx.data.data.find(item => item.id === deps.id))],
    ["edit-user", deps => deps.openModal("user-edit", deps.ctx.data.data.find(item => item.id === deps.id))],
    ["edit-member", deps => deps.openModal("member", deps.ctx.data.members.data.find(item => item.user_id === deps.id))],
    ["transfer-owner", deps => deps.openModal("transfer-owner", deps.ctx.data.members.data.find(item => item.user_id === deps.id))],
    ["toggle-user", deps => deps.openModal("toggle-user", deps.ctx.data.data.find(item => item.id === deps.id))],
    ["page", deps => changedQuery({ page: Number(deps.id) })],
    ["audit-page", deps => {
      // 审计列表游标翻页（stage 31-2，29-5 残留）：上一页栈只记在内存里
      // （ctx.auditCursors）；下一页把当前页游标入栈（第 1 页入 null），上一页
      // 出栈；栈空时回到第 1 页（不带游标）。筛选/搜索会把 page 置 1 并清空栈，
      // 陈旧游标不会带进新筛选的请求。
      const stack = deps.ctx.auditCursors || (deps.ctx.auditCursors = []);
      if (deps.id === "prev") {
        const cursor = stack.pop();
        changedQuery(cursor ? { cursor, page: Math.max(1, deps.ctx.page - 1) } : { cursor: "", page: 1 });
      } else {
        stack.push(deps.ctx.page > 1 ? deps.ctx.params.get("cursor") || null : null);
        changedQuery({ cursor: deps.id, page: deps.ctx.page + 1 });
      }
    }],
    ["clear-search", () => changedQuery({ page: 1, q: "" })],
    ["template", deps => template(deps.id)],
    ["select-workspace", deps => { deps.ctx.ui.workspaceId = deps.id; deps.persist(); deps.navigate("/home"); }],
    ["preview", async deps => { const epoch = deps.ctx.epoch; const result = await deps.api.request(`/workspaces/${deps.ctx.workspace.id}/datasets/${deps.ctx.data.item.id}/versions/${deps.id}/preview?limit=20`); if (epoch === deps.ctx.epoch) { deps.ctx.data.preview = result.data; deps.render(); document.getElementById("samples")?.scrollIntoView({ block: "start", behavior: "smooth" }); } }],
    ["dataset-report", async deps => { const [datasetId, versionId] = String(deps.id).split(":"); const result = await deps.api.request(`/workspaces/${deps.ctx.workspace.id}/datasets/${datasetId}/versions/${versionId}/report`); deps.openModal("dataset-report", result.data); }],
    ["session-revoke", deps => { deps.openModal("session-revoke-own-confirm", (deps.ctx.data.sessions || []).find(s => s.id === deps.id)); }],
    ["session-revoke-others", deps => { const others = (deps.ctx.data.sessions || []).filter(s => !s.current); deps.openModal("session-revoke-others-confirm", { other_count: others.length }); }],
    ["admin-job-stop", async deps => { const [ws, jobId] = String(deps.id).split(":"); await deps.api.request(`/workspaces/${ws}/jobs/${jobId}/stop`, { method: "POST" }); deps.toast("已提交停止/取消"); await deps.load(); }],
    ["admin-job-retry", async deps => { const [ws, jobId] = String(deps.id).split(":"); const res = await deps.api.request(`/workspaces/${ws}/jobs/${jobId}/retry`, { method: "POST" }); deps.toast("已创建重跑草稿"); deps.navigate(`/runs/${res.data.id}?workspace=${ws}`); }],
    ["admin-job-clone", async deps => { const [ws, jobId] = String(deps.id).split(":"); const res = await deps.api.request(`/workspaces/${ws}/jobs/${jobId}/clone`, { method: "POST" }); deps.toast("已创建副本草稿"); deps.navigate(`/runs/${res.data.id}?workspace=${ws}`); }],
  ]);

  document.addEventListener("click", async event => {
    const button = event.target.closest("[data-action]");
    if (!button || button.disabled || busy) return;
    const { action, id, group } = button.dataset;
    const deps = { api, ctx, load, render, persist, navigate, toast, openModal, closeModal, button, action, id, group };
    try {
      for (const handle of clickPipeline) if (await handle(deps)) return;
      await clickActions.get(action)?.(deps);
    } catch (error) { toast(errorMessage(error)); }
  });

  document.addEventListener("change", event => {
    captureAnnotation(event.target, ctx);
    if (event.target.matches("[data-processing-kind],[data-processing-version]")) syncProcessing(event.target.form, ctx);
    pageChanged(event.target, ctx, render);
    if (event.target.matches("[data-query-filter]")) changedQuery({ [event.target.dataset.queryFilter]: event.target.value, page: 1 });
    // 57-10：仅看停滞开关——checkbox 的 value 是固定值，不能走上面的
    // data-query-filter 分支，改按勾选状态写 stalled=true / 去掉该参数。
    if (event.target.matches("[data-stalled-filter]")) changedQuery({ stalled: event.target.checked ? "true" : "", page: 1 });
    if (event.target.matches("[data-grace-days-select]")) {
      // 宽限期选择器（stage 30-2，28-2 残留）：选“自定义天数”时只展开
      // 输入框，不改 URL；选预设时隐藏输入框并按旧口径写 URL 刷新列表。
      const custom = document.querySelector("[data-grace-days-custom]");
      if (event.target.value === "custom") { if (custom) { custom.hidden = false; custom.focus(); } return; }
      if (custom) custom.hidden = true;
      syncInlineHint("[data-grace-days-hint]", "");
      changedQuery({ grace_days: event.target.value, page: 1 });
    }
    if (event.target.matches("[data-job-model]")) workflowModelChanged(event.target.form, ctx);
    if (event.target.matches("[data-resource-kind]")) { syncResourceNodes(event.target, ctx.data.nodes || []); syncMockNodeHint(event.target.form, ctx.data.nodes || []); }
    // 演示节点提示联动（stage 51-3）：改选节点或设备种类时刷新提示显隐；
    // 设备变化还会重建节点下拉，提示同样要跟着刷新。
    if (event.target.matches('[name="node_id"]')) syncMockNodeHint(event.target.form, ctx.data.nodes || []);
    if (event.target.matches("[data-inference-mode]")) workflowOutputModeChanged(event.target.form);
    if (event.target.matches("[data-enroll-platform]")) {
      const form = event.target.form, mode = event.target.value;
      form.querySelector("[data-image-field]").hidden = mode !== "docker";
      form.elements.namedItem("image").required = mode === "docker";
      form.elements.namedItem("state_dir").value = mode === "windows" ? "D:/model-training-worker" : mode === "linux" ? "~/.local/share/model-training-worker" : "/opt/model-training-worker";
      form.elements.namedItem("training_python").value = mode === "windows" ? "python" : "python3";
    }
    if (event.target.matches("[data-auto-refresh]")) { ctx.ui.autoRefresh = event.target.checked; persist(); render(); }
    if (event.target.matches("[data-workspace-select]")) {
      ctx.ui.workspaceId = event.target.value; persist();
      ctx.assetId ? navigate(`/${ctx.kind}`) : /^\/runs\/[^/]+$/.test(ctx.path) ? navigate("/runs") : load();
    }
    if (event.target.matches("[data-task-choice]") && ctx.ui.modal?.kind === "model-new") {
      document.querySelector('[name="trainer_id"]').innerHTML = options(ctx.templates.filter(item => item.task_type === event.target.value).map(item => [item.id, item.name]));
    }
    if (event.target.matches("[data-batch-limit]")) {
      // 存储对账确认清理的批大小联动（stage 29-4，32-4 改下拉 + 自定义
      // 输入）：选“自定义数量”时只展开输入框并聚焦，不改提示；选预设时
      // 隐藏输入框，分批提示按所选批大小更新文案，孤儿数不超过所选批大小
      // 时隐藏提示。
      const custom = document.querySelector("[data-batch-limit-custom]");
      if (event.target.value === "custom") { if (custom) { custom.hidden = false; custom.focus(); } return; }
      if (custom) custom.hidden = true;
      syncInlineHint("[data-batch-limit-hint]", "");
      const notice = document.querySelector("[data-batch-notice]");
      if (notice) {
        const limit = Number(event.target.value);
        notice.hidden = Number(event.target.dataset.orphanCount || 0) <= limit;
        notice.textContent = `孤儿文件较多，本次最多清理前 ${limit} 个，清理后可继续下一批。`;
      }
    }
  });

  // 会话页用户搜索框实时搜索（stage 31-4，27-2 残留）：输入后 300ms 防抖
  // 再写 URL 刷新，输入过程中不发请求；该输入框不再挂 data-query-filter，
  // change 事件（回车/失焦）不再触发它，避免与防抖重复导航。
  let liveFilterTimer = null;
  let graceDaysTimer = null;
  let batchLimitTimer = null;
  document.addEventListener("input", event => {
    captureAnnotation(event.target, ctx);
    if (event.target.matches("[data-grace-days-custom]")) {
      // 宽限期自定义天数实时校验（stage 32-2，30-2/31-4 残留；39-3 清空
      // 回落默认）：输入后 300ms 防抖再校验并写 URL，输入过程中不发请求；
      // change 事件不再处理它，避免回车/失焦时与防抖重复导航；清空输入时
      // 写回默认宽限期（7 天，删 grace_days 参数）并刷新列表，不再停在空
      // 值按旧宽限期展示；清空是主动操作，不提示。
      clearTimeout(graceDaysTimer);
      const target = event.target;
      // 输入过程实时校验（stage 53-4）：输入时即时给 inline 提示，不导航、
      // 不改 URL、不冲掉输入中的值；防抖后仍按原口径写 URL 或回落默认。
      const immediate = String(target.value ?? "").trim();
      syncInlineHint("[data-grace-days-hint]", immediate === "" || (/^\d+$/.test(immediate) && Number(immediate) <= 365) ? "" : "请输入 0–365 的整数天数");
      graceDaysTimer = setTimeout(() => {
        const value = String(target.value ?? "").trim();
        if (value === "") {
          // 清空回落默认（stage 39-3；40-2）：导航后自定义输入框已隐藏，
          // 焦点交回宽限期下拉（与批大小清空时焦点交回下拉同一口径），
          // 不再记自定义输入框（恢复时按 hidden 丢弃，焦点自然丢失）。
          const select = document.querySelector("[data-grace-days-select]");
          if (select) rememberFocus(ctx, "[data-grace-days-select]", select);
          changedQuery({ grace_days: "", page: 1 });
          return;
        }
        if (/^\d+$/.test(value) && Number(value) <= 365) {
          // 导航后恢复焦点与光标（stage 39-2）：先记下目标再改 URL。
          rememberFocus(ctx, "[data-grace-days-custom]", target);
          changedQuery({ grace_days: value, page: 1 });
          return;
        }
        // 非法值回落默认（stage 40-2，39-3 残留）：与清空分支同一口径，
        // 焦点交回宽限期下拉，不再记已隐藏的自定义输入框。
        toast("请输入 0–365 的整数天数，已恢复默认宽限期（7 天）");
        const select = document.querySelector("[data-grace-days-select]");
        if (select) rememberFocus(ctx, "[data-grace-days-select]", select);
        changedQuery({ grace_days: "", page: 1 });
      }, 300);
      return;
    }
    if (event.target.matches("[data-batch-limit-custom]")) {
      // 批大小自定义数量实时校验（stage 32-4，29-4 残留；与 32-2 的宽限期
      // 自定义同一模式；39-3 清空回落默认）：输入后 300ms 防抖再校验并
      // 更新分批提示，输入过程中不发请求；change 事件不处理它，避免回车/
      // 失焦时重复动作；清空输入时写回默认批大小 100（下拉选回 100、输入
      // 框清空隐藏、提示按 100 更新、焦点交回下拉），不再停在空值按旧批
      // 大小展示；清空是主动操作，不提示；非法值提示并回落默认 100（下拉
      // 选回 100、输入框清空隐藏，提示按 100 更新）。
      clearTimeout(batchLimitTimer);
      const target = event.target;
      // 输入过程实时校验（stage 53-4，与宽限期自定义同一口径）：输入时即时
      // 给 inline 提示，不导航、不改 URL、不冲掉输入中的值；防抖后仍按原
      // 口径更新分批提示或回落默认。
      const immediate = String(target.value ?? "").trim();
      syncInlineHint("[data-batch-limit-hint]", immediate === "" || (/^\d+$/.test(immediate) && Number(immediate) >= 1 && Number(immediate) <= 1000) ? "" : "请输入 1–1000 的整数批大小");
      batchLimitTimer = setTimeout(() => {
        const value = String(target.value ?? "").trim();
        if (value === "") {
          const notice = document.querySelector("[data-batch-notice]");
          const select = document.querySelector("[data-batch-limit]");
          const orphanCount = Number(select?.dataset.orphanCount || 0);
          if (select) { select.value = "100"; select.focus?.({ preventScroll: true }); }
          target.value = ""; target.hidden = true;
          syncInlineHint("[data-batch-limit-hint]", "");
          if (notice) {
            notice.hidden = orphanCount <= 100;
            notice.textContent = "孤儿文件较多，本次最多清理前 100 个，清理后可继续下一批。";
          }
          return;
        }
        const notice = document.querySelector("[data-batch-notice]");
        const select = document.querySelector("[data-batch-limit]");
        const orphanCount = Number(select?.dataset.orphanCount || 0);
        if (/^\d+$/.test(value) && Number(value) >= 1 && Number(value) <= 1000) {
          if (notice) {
            const limit = Number(value);
            notice.hidden = orphanCount <= limit;
            notice.textContent = `孤儿文件较多，本次最多清理前 ${limit} 个，清理后可继续下一批。`;
          }
          return;
        }
        toast("请输入 1–1000 的整数批大小，已恢复默认批大小（100 个）");
        if (select) { select.value = "100"; select.focus?.({ preventScroll: true }); }
        target.value = ""; target.hidden = true;
        syncInlineHint("[data-batch-limit-hint]", "");
        if (notice) {
          notice.hidden = orphanCount <= 100;
          notice.textContent = "孤儿文件较多，本次最多清理前 100 个，清理后可继续下一批。";
        }
      }, 300);
      return;
    }
    if (event.target.matches("[data-command-palette-input]")) {
      // 命令面板输入即筛（stage 57-5）：只改列表 DOM，不导航、不重渲染；
      // 查询词与选中序号记在 modal 上，供 ↑↓/回车复用。
      // stage 57-6 搜索直达：先立即按命令筛选给即时反馈，再 300ms 防抖查
      // 作业/数据集/模型/训练项目/计算节点/数据处理任务/标注批次（查询词 ≥2 字且有工作空间时才发请求），结果回来后
      // 只在面板仍开着且查询词未变时合并进列表；请求失败静默保留命令列表。
      const modal = ctx.ui.modal;
      if (!modal || modal.kind !== "command-palette") return;
      modal.query = event.target.value;
      modal.selected = 0;
      modal.searchResults = [];
      const list = document.querySelector("[data-command-palette-list]");
      if (list) list.innerHTML = paletteListHtml(filterCommands(paletteCommands(ctx), modal.query), 0);
      clearTimeout(paletteSearchTimer);
      paletteSearchController?.abort();
      const query = modal.query;
      paletteSearchTimer = setTimeout(() => {
        if (query.trim().length < 2 || !ctx.workspace) return;
        paletteSearchController = new AbortController();
        searchPaletteItems(api, ctx.workspace.id, query, paletteSearchController.signal)
          .then(results => {
            if (ctx.ui.modal !== modal || modal.query !== query) return;
            modal.searchResults = results;
            const current = document.querySelector("[data-command-palette-list]");
            if (current) current.innerHTML = paletteListHtml(visiblePaletteItems(ctx, modal), modal.selected ?? 0);
          })
          .catch(() => {});
      }, 300);
      return;
    }
    if (event.target.matches("[data-param-range]")) {
      // 训练向导数值参数输入过程实时校验（stage 56-3，53-4 口径收口）：
      // 输入时即时给输入框旁的 inline 提示，不导航、不改值、不触发重渲染；
      // 空值不提示，提交时仍走 wizard-next 的 form.reportValidity() 原生校验。
      syncInlineHint(`[data-param-hint="${event.target.dataset.paramRange}"]`, validateParamValue(event.target.dataset.paramRange, event.target.value));
      return;
    }
    if (!event.target.matches("[data-live-filter]")) return;
    clearTimeout(liveFilterTimer);
    const target = event.target;
    liveFilterTimer = setTimeout(() => {
      // 导航后恢复焦点与光标（stage 39-2）：先记下目标再改 URL。
      rememberFocus(ctx, `[data-live-filter="${target.dataset.liveFilter}"]`, target);
      changedQuery({ [target.dataset.liveFilter]: target.value, page: 1 });
    }, 300);
  });

  document.addEventListener("submit", async event => {
    const form = event.target.closest("[data-form]");
    if (!form) return;
    event.preventDefault();
    if (busy || ctx.pageBusy) return;
    const data = new FormData(form), type = form.dataset.form;
    if (type === "search") { changedQuery({ q: data.get("q"), page: 1 }); return; }
    if (type === "logs-search") { changedQuery({ log_q: data.get("log_q") }); return; }
    if (type === "evaluation-compare") {
      const ids = data.getAll("ids");
      if (ids.length < 2 || ids.length > 6) { toast("请选择2～6个已完成评估"); return; }
      const query = new URLSearchParams(); ids.forEach(id => query.append("ids", id));
      navigate(`/evaluation/compare?${query}`); return;
    }
    if (type === "job-compare") {
      const ids = data.getAll("job_ids");
      if (ids.length !== 2) { toast("请选择两条训练作业"); return; }
      const query = new URLSearchParams(); ids.forEach(id => query.append("job_ids", id));
      navigate(`/runs/compare?${query}`); return;
    }
    if (type === "training-wizard") {
      const draft = ensureDraft(ctx); captureDraft(draft, data);
      if (draft.step < 3) { draft.step++; render(); return; }
    }
    if (["setup", "register", "reset-password"].includes(type) && data.get("password") !== data.get("confirm")) { showError("[data-auth-error]", "两次输入的密码不一致"); return; }
    busy = true;
    // 提交加载态（56-4）：禁用按钮并换成“正在保存…”；文案用 innerHTML
    // 存取，按钮里的箭头图标在失败恢复后仍在（此前用 textContent 存取，
    // 恢复时图标会被永久抹掉，直到整页重渲染）。
    const submit = event.submitter || form.querySelector('[type="submit"]'); submit.disabled = true; const caption = submit.innerHTML; submit.innerHTML = "正在保存…";
    try {
      if (type === "annotation-result") {
        await saveAnnotation(api, ctx, form, event.submitter?.value === "submit");
        toast("标注已保存"); await load(); return;
      }
      if (type === "training-wizard") {
        const destination = await persistTraining(api, ctx, event.submitter?.value === "submit");
        ctx.wizard = null; toast(event.submitter?.value === "submit" ? "训练已提交" : "草稿已保存"); navigate(destination); return;
      }
      if (type === "dataset-import") {
        const destination = await persistImport(api, syncImport(ctx, form));
        ctx.importDraft = null; ctx.annotationDrafts = null; ctx.dataChoices = null; toast("数据版本已导入"); navigate(destination); return;
      }
      if (type === "reset-password") {
        await api.request("/auth/password-reset", { method: "POST", body: { account: data.get("account"), code: String(data.get("code") || "").trim(), password: data.get("password") }, quietAuth: true });
        toast("密码已重置，请使用新密码登录"); navigate("/login"); return;
      }
      if (["setup", "login", "register"].includes(type)) {
        if (type === "register") await api.request("/auth/register", { method: "POST", body: { account: data.get("account"), display_name: data.get("display_name"), password: data.get("password"), invitation: String(data.get("invitation") || "").trim() || null }, quietAuth: true });
        if (type === "setup") await api.request("/setup", { method: "POST", body: { account: data.get("account"), display_name: data.get("display_name"), password: data.get("password") }, quietAuth: true });
        await api.request("/auth/login", { method: "POST", body: { account: data.get("account"), password: data.get("password") }, quietAuth: true });
        if (type === "setup") {
          const result = await api.request("/workspaces", { method: "POST", body: { name: data.get("workspace_name") || "研发工作空间" } });
          ctx.ui.workspaceId = result.data.id; persist();
        }
        history.replaceState(null, "", "#/home"); await load(); return;
      }
      const modal = ctx.ui.modal;
      if (!modal) return;
      const base = `/workspaces/${modal.workspaceId}`;
      const kind = ctx.kind;
      let destination = "";
      const feature = await saveProject(api, modal, data) || await saveKey(api, modal, data) || await saveQuery(api, modal, data) || await saveParameterTemplate(api, modal, data, ctx) || await saveGovernance(api, modal, data, ctx) || await saveAssistant(api, modal, data, ctx) || await saveDataWorkflow(api, modal, data, ctx) || await saveAdministration(api, modal, data, ctx) || await saveCompute(api, modal, data, ctx) || await saveWorkflow(api, modal, data, ctx);
      if (feature) destination = feature.destination || "";
      else switch (modal.kind) {
        case "workspace-new": {
          const result = await api.request("/workspaces", { method: "POST", body: { name: data.get("name") } });
          ctx.ui.workspaceId = result.data.id; persist(); destination = "/space"; break;
        }
        case "model-new": case "dataset-new": {
          const model = modal.kind === "model-new";
          const payload = { name: data.get("name"), task_type: data.get("task_type"), description: data.get("description") };
          if (model) Object.assign(payload, { trainer_id: data.get("trainer_id"), source_ref: data.get("source_ref") });
          const result = await api.request(`${base}/${model ? "models" : "datasets"}`, { method: "POST", body: payload });
          destination = `/${model ? "models" : "datasets"}/${result.data.id}`; break;
        }
        case "asset-edit": await api.request(`${base}/${kind}/${modal.item.id}`, { method: "PATCH", revision: modal.item.revision, body: { name: data.get("name"), description: data.get("description") } }); break;
        case "model-version": await api.request(`${base}/models/${modal.item.id}/versions`, { method: "POST", body: { version: data.get("version"), source_ref: data.get("source_ref") } }); break;
        case "model-upload": { const file = new FormData(); file.append("version", data.get("version")); file.append("file", data.get("file")); await api.request(`${base}/models/${modal.item.id}/versions/upload`, { method: "POST", body: file }); break; }
        case "dataset-version": { const file = new FormData(); file.append("file", data.get("file")); await api.request(`${base}/datasets/${modal.item.id}/versions`, { method: "POST", body: file }); break; }
        case "member": {
          const quota = Object.fromEntries(QUOTAS.filter(([k]) => String(data.get(`quota_${k}`) || "").trim() !== "").map(([k]) => [k, Number(data.get(`quota_${k}`))]));
          await api.request(`${base}/members`, { method: "POST", body: { ...(modal.item.user_id ? { user_id: modal.item.user_id } : { account: data.get("account") }), role: data.get("role"), quota } });
          break;
        }
        case "transfer-owner":
          await api.request(`${base}/transfer-owner`, { method: "POST", revision: ctx.workspace.revision, body: { user_id: modal.item.user_id } });
          break;
        case "group-new": case "group-edit": await api.request(`/admin/groups${modal.item.id ? `/${modal.item.id}` : ""}`, { method: modal.item.id ? "PATCH" : "POST", revision: modal.item.revision, body: { name: data.get("name"), ...policy(data) } }); break;
        case "user-new": case "user-edit": {
          const payload = { display_name: data.get("display_name"), group_id: data.get("group_id") || null, is_admin: data.get("is_admin") === "true", ...policy(data) };
          if (modal.kind === "user-new") Object.assign(payload, { account: data.get("account"), password: data.get("password") });
          await api.request(`/admin/users${modal.item.id ? `/${modal.item.id}` : ""}`, { method: modal.item.id ? "PATCH" : "POST", revision: modal.item.revision, body: payload }); break;
        }
        case "toggle-user": await api.request(`/admin/users/${modal.item.id}`, { method: "PATCH", revision: modal.item.revision, body: { active: !modal.item.active } }); break;
        case "examples": if (!data.getAll("examples").length) throw new Error("请选择示例资产"); else await addExamples(api, modal.workspaceId, data.getAll("examples")); break;
      }
      if (ctx.ui.modal === modal) { ctx.ui.modal = null; toast(feature?.toast || "已保存"); destination ? navigate(destination) : await load(); }
    } catch (error) {
      if (type === "training-wizard") ctx.wizard.error = errorMessage(error);
      if (type === "dataset-import") ctx.importDraft.error = errorMessage(error);
      showError(type === "dialog" ? "[data-modal-error]" : type === "annotation-result" ? "[data-annotation-error]" : type === "training-wizard" ? "[data-wizard-error]" : type === "dataset-import" ? "[data-import-error]" : "[data-auth-error]", error);
    }
    finally { busy = false; if (submit.isConnected) { submit.disabled = false; submit.innerHTML = caption; } }
  });

  document.addEventListener("keydown", event => {
    // 命令面板全局快捷键（stage 57-5）：Ctrl/⌘ K 唤起或关闭；输入框、
    // 文本域、下拉框里打字时不触发；未登录或已有其他弹窗时不打开。
    if ((event.metaKey || event.ctrlKey) && (event.key === "k" || event.key === "K")) {
      const target = event.target;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable)) return;
      if (!ctx.session) return;
      event.preventDefault();
      if (ctx.ui.modal?.kind === "command-palette") closeModal();
      else if (!ctx.ui.modal) openModal("command-palette");
      return;
    }
    const dialog = document.querySelector('[role="dialog"]');
    if (!dialog) return;
    if (ctx.ui.modal?.kind === "command-palette" && event.target?.matches?.("[data-command-palette-input]")) {
      const modal = ctx.ui.modal;
      // stage 57-6：键盘导航与列表渲染共用 visiblePaletteItems（已筛命令 +
      // 已返回的搜索结果），避免 ↑↓/回车跳过搜索直达项。
      const filtered = visiblePaletteItems(ctx, modal);
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        modal.selected = clampSelected((modal.selected ?? 0) + (event.key === "ArrowDown" ? 1 : -1), filtered.length);
        const list = document.querySelector("[data-command-palette-list]");
        if (list) list.innerHTML = paletteListHtml(filtered, modal.selected);
        return;
      }
      if (event.key === "Enter") {
        // keydown 里 preventDefault，避免回车触发表单隐式提交（弹窗
        // 是 readOnly、无提交按钮，Enter 只应执行当前选中命令）。
        event.preventDefault();
        const command = filtered[clampSelected(modal.selected ?? 0, filtered.length)];
        if (command) { closeModal(); navigate(command.href); }
        return;
      }
    }
    if (event.key === "Escape" && !busy) { closeModal(); return; }
    if (event.key === "Tab") {
      const elements = [...dialog.querySelectorAll('button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),a[href]')].filter(item => item.getClientRects().length);
      const first = elements[0], last = elements.at(-1);
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    }
  });
}
