import { badge, breadcrumb, btn, can, card, date, e, fieldsInfo, input, link, options, pageHeader, pager, raw, select, table, tag, toolbar } from "./components.js?v=stage22a-sample-scroll-2";
import { historyHtml } from './governance.js?v=stage22a-sample-scroll-2';
import { devicePurposes, metricSources, resourceIsolation } from './labels.js?v=stage22a-sample-scroll-2';
import { renderResourceDashboard } from './resource-dashboard.js?v=stage22a-sample-scroll-2';

export const isComputePage = path => ["/monitor", "/admin/resources"].includes(path);

const resourceTab = (ctx, admin) => {
  const allowed = admin ? ["overview", "devices", "nodes", "connect"] : ["overview", "devices", "nodes"];
  const value = ctx.params?.get("tab") || "overview";
  return allowed.includes(value) ? value : "overview";
};

const resourceDays = ctx => ["1", "7", "30"].includes(ctx.params?.get("days")) ? ctx.params.get("days") : "7";

export async function loadCompute(api, ctx, signal) {
  const admin = ctx.path === "/admin/resources";
  if (!admin && !ctx.workspace) return { data: [] };
  const tab = resourceTab(ctx, admin);
  const detailId = ctx.params.get("node");
  if (detailId) {
    const detail = (await api.request(`/resources/nodes/${encodeURIComponent(detailId)}`, { signal })).data;
    const device = ctx.params.get('device') || detail?.devices[0]?.id;
    const history = device ? (await api.request(`/resources/nodes/${detail.id}/history?device_id=${encodeURIComponent(device)}&hours=${encodeURIComponent(ctx.params.get('hours') || 24)}`, { signal })).data : null;
    return { detail, history };
  }
  if (tab === "overview") {
    const endpoint = admin ? "/admin/resources/overview" : `/workspaces/${ctx.workspace.id}/resources/overview`;
    const dashboard = (await api.request(`${endpoint}?days=${resourceDays(ctx)}`, { signal })).data;
    return { dashboard };
  }
  const base = admin ? "/admin/nodes" : `/workspaces/${ctx.workspace.id}/resources`;
  const query = new URLSearchParams({ page: ctx.page, page_size: 20, q: ctx.q, include_summary: "true" });
  for (const key of ["device_kind", "purpose"]) if (ctx.params.get(key)) query.set(key, ctx.params.get(key));
  const [nodes, runtime] = await Promise.all([
    api.request(`${base}?${query}`, { signal }),
    ctx.session.user.is_admin && ctx.session.access.actions.includes("resources.manage") ? api.request("/admin/worker-runtimes", { signal }) : null,
  ]);
  const connection = ctx.resourceConnection;
  let receipt;
  if (connection?.id) receipt = (await api.request(`/resources/enrollments/${connection.id}`, { signal })).data;
  return { ...nodes, runtime: runtime?.data, connectionReceipt: receipt };
}

const nodeRoute = (ctx, node) => `${ctx.path}?node=${encodeURIComponent(node.id)}`;
const hostLabel = inventory => inventory?.host_id ? String(inventory.host_id).slice(0, 16) : "未上报";
const sourceLabel = (node, device) => device.kind === "cuda"
  ? "GPU 实测"
  : metricSources[node.inventory?.metrics_source] || metricSources.unknown;
function summaryTags(summary) {
  if (!summary) return "";
  const { nodes, cpu, cuda } = summary;
  const disconnected = cpu.disconnected_occupied + cuda.disconnected_occupied;
  return `<div class="live-detail-meta" role="group" aria-label="资源汇总">${tag(`在线节点 ${nodes.online} / ${nodes.total}`)}${tag(`CPU 占用 ${cpu.occupied} / ${cpu.total}`)}${tag(`GPU 占用 ${cuda.occupied} / ${cuda.total}`)}${disconnected ? tag(`失联占用 ${disconnected}`) : ""}</div>`;
}

export function renderCompute(ctx) {
  const admin = ctx.path === "/admin/resources";
  const tab = resourceTab(ctx, admin);
  const manage = ctx.session.user.is_admin ? ctx.session.access.actions.includes("resources.manage") : can(ctx, "resources.manage");
  const nodes = ctx.data.data || [];
  if (ctx.data.detail) return renderNode(ctx, ctx.data.detail, manage);
  const tabItems = [["overview", "总览"], ["devices", "设备"], ["nodes", "计算节点"], ...(admin ? [["connect", "接入新节点"]] : [])];
  const tabs = `<div class="tabs">${tabItems.map(([key, label]) => `<a class="tab ${tab === key ? "active" : ""}" href="#${ctx.path}?tab=${key}">${label}</a>`).join("")}</div>`;
  if (tab === "overview") {
    const days = resourceDays(ctx);
    const range = `<select class="select resource-range" data-query-filter="days" aria-label="统计范围">${options([["1", "近 1 天"], ["7", "近 7 天"], ["30", "近 30 天"]], days)}</select>${btn("刷新", "refresh")}`;
    return pageHeader("资源运行统计", "", range) + tabs + renderResourceDashboard(ctx);
  }
  const actions = admin && manage ? btn("生成接入命令", "modal", "enroll-new", "primary", !ctx.workspace) +
    btn("创建模拟节点", "modal", "mock-node-new", "secondary", !ctx.workspace) +
    (ctx.data.runtime?.local_enabled ? btn("接入本机", "modal", "local-worker", "secondary", !ctx.workspace) + btn("停止本机 Worker", "modal", "local-stop") : "") : "";
  let content = "";
  if (tab === "connect") content = renderConnection(ctx, actions);
  else if (tab === "nodes") content = table(["节点", "空间", "宿主", "操作系统", "GPU", "状态", "最近心跳", "操作"], nodes.map(node => [
    raw(link(node.name, nodeRoute(ctx, node)) + (node.inventory.is_mock ? " " + tag("模拟") : "")), ctx.workspaces.find(space => space.id === node.workspace_id)?.name || "—", hostLabel(node.inventory), node.inventory.platform,
    node.devices.filter(device => device.kind === "cuda" && device.present).length, raw(badge(node.status)), date(node.last_seen_at),
    manage ? raw(btn("配置", "node-config", node.id) + (node.managed_mock ? "" : btn("探测", "node-probe", node.id))) : "—",
  ])) + pager(ctx.data.pagination, "个节点");
  else content = nodes.length ? nodes.map(node => `<div class="section-heading"><h2><a class="entity-link" href="#${e(nodeRoute(ctx, node))}">${e(node.name)}</a></h2>${badge(node.status)}${node.inventory.is_mock ? tag("模拟节点") : ""}${tag(`宿主 ${hostLabel(node.inventory)}`)}</div>` +
    table(["设备", "类型", "用途", "来源", "显存 / 内存", "利用率", "状态", "运行时"], node.devices.filter(device => device.present || device.reserved_execution_id).map(device => [
      device.name, raw(tag(device.kind === "cuda" ? "GPU" : "CPU")), raw(tag(devicePurposes[device.purpose] || devicePurposes.shared)), raw(tag(sourceLabel(node, device))), device.memory_mb ? `${device.memory_mb} MiB` : "—",
      device.metrics.utilization === null || device.metrics.utilization === undefined ? "—" : `${device.metrics.utilization}%`, raw(badge(device.status)),
      raw(tag(device.kind === "cuda" ? node.inventory.runtime.cuda_available ? "CUDA 就绪" : "CUDA 未就绪" : node.inventory.runtime.torch_version ? "PyTorch" : "待配置")),
    ]))).join("") + pager(ctx.data.pagination, "个节点") : `<div class="empty-state"><h3>尚未接入计算节点</h3>${actions}</div>`;
  const filters = `<select class="select filter-select" data-query-filter="device_kind" aria-label="设备类型">${options([["", "全部设备"], ["cpu", "CPU"], ["cuda", "GPU"]], ctx.params.get("device_kind") || "")}</select>` +
    `<select class="select filter-select" data-query-filter="purpose" aria-label="设备用途">${options([["", "全部用途"], ...Object.entries(devicePurposes)], ctx.params.get("purpose") || "")}</select>`;
  return pageHeader(admin ? "资源管理" : "资源监控", "", actions) + tabs +
    (tab === "connect" ? "" : summaryTags(ctx.data.summary) + toolbar(ctx.q, filters, "搜索节点")) + content;
}

function renderNode(ctx, node, manage) {
  const actions = manage ? btn("配置", "node-config", node.id) + (node.managed_mock ? "" : '<a class="btn btn-secondary" href="/api/worker/v1/bundle" download="worker.pyz">下载 Worker</a>' + btn("重新探测", "node-probe", node.id)) + btn(node.enabled ? "暂停接收" : "恢复接收", "node-toggle", node.id) + btn(node.managed_mock ? "退役模拟节点" : "撤销接入", "node-revoke", node.id, "danger") : "";
  const runtime = node.inventory.runtime;
  const inventory = node.inventory;
  const isolation = resourceIsolation[inventory.isolation] || inventory.isolation || resourceIsolation.unknown;
  const source = metricSources[inventory.metrics_source] || inventory.metrics_source || metricSources.unknown;
  return breadcrumb([["计算节点", ctx.path], [node.name]]) + pageHeader(node.name, "", actions) +
    `<div class="live-detail-meta">${badge(node.status)}${node.probe_request_id ? tag("探测处理中") : ""}</div>` +
    fieldsInfo([["主机", e(inventory.hostname)], ["资源类型", tag(inventory.is_mock ? "模拟节点" : "真实节点")], ["宿主标识", `<span class="live-break">${e(inventory.host_id || "未上报")}</span>`],
      ["运行方式", tag(isolation)], ["指标来源", tag(source)], ["系统", e(inventory.platform)], ["CPU 线程", e(inventory.cpu_count)],
      ["内存", inventory.memory_mb ? `${inventory.memory_mb} MiB` : "—"],
      ...(inventory.host_cpu_count ? [["宿主 CPU 线程", e(inventory.host_cpu_count)]] : []),
      ...(inventory.host_memory_mb ? [["宿主内存", `${inventory.host_memory_mb} MiB`]] : []),
      ["最近心跳", date(node.last_seen_at)], ["最近探测", date(node.last_inventory_at)],
      ["PyTorch", e(runtime.torch_version || "未安装")], ["CUDA", e(runtime.cuda_version || "—")], ['Worker 状态', tag(runtime.execution_contract_version >= 1 ? '已就绪' : '需升级')], ["执行槽位", e(node.slots)], ["工作空间", e(ctx.workspaces.find(space => space.id === node.workspace_id)?.name || "—")]]) +
    `<div class="section-heading"><h2>设备清单</h2></div>` + table(["设备", "标识", "用途", "来源", "显存 / 内存", "状态", "操作"], node.devices.map(device => [device.name, raw(`<span class="live-break">${e(device.hardware_id)}</span>`), raw(tag(devicePurposes[device.purpose] || devicePurposes.shared)), raw(tag(sourceLabel(node, device))), `${device.memory_mb} MiB`, raw(badge(device.status)),
      (ctx.session.user.is_admin && manage) || (can(ctx, "members.manage") && node.workspace_id === ctx.workspace?.id)
        ? raw(btn('配置策略', 'gov-device-policy', device.id) + (ctx.session.user.is_admin && manage && device.reserved_execution_id ? btn('执行核查', 'gov-review', device.reserved_execution_id) : ''))
        : '—'])) +
    `<div class="heading-actions console-section-actions"><select class="select" data-query-filter="device" aria-label="监控设备">${options(node.devices.map(device => [device.id, device.name]), ctx.data.history?.device_id)}</select><select class="select" data-query-filter="hours" aria-label="监控时段">${options([[1, '近1小时'], [6, '近6小时'], [24, '近24小时'], [168, '近7天']], ctx.params.get('hours') || 24)}</select></div>` + historyHtml(ctx.data.history, node.devices.find(device => device.id === ctx.data.history?.device_id)?.kind) +
    (node.inventory.errors?.length ? `<div class="section-heading"><h2>探测结果</h2></div><div class="live-permissions">${node.inventory.errors.map(tag).join("")}</div>` : "");
}

function renderConnection(ctx, actions) {
  const connection = ctx.resourceConnection;
  if (!connection) return `<div class="live-pending">${actions}${tag("等待生成接入命令")}</div>`;
  const receipt = ctx.data.connectionReceipt;
  const status = receipt?.status || (connection.node_id ? "已接入" : "正在启动");
  return `<div class="section-heading"><h2>连接状态</h2>${badge(status)}</div><div class="live-detail-meta">${connection.expires_at ? tag(`有效至 ${date(connection.expires_at)}`) : ""}${receipt?.node_id || connection.node_id ? `<a class="entity-link" href="#${ctx.path}?node=${e(receipt?.node_id || connection.node_id)}">查看节点</a>` : ""}</div>` +
    (connection.display_command ? card(`<div class="card-header"><h2>执行命令</h2>${btn("复制完整命令", "copy-join")}</div><pre class="template-preview compute-command">${e(connection.display_command)}</pre>`) : "") +
    `<div class="heading-actions" style="margin-top:20px">${connection.id && status === "等待连接" ? btn("撤销接入码", "enrollment-revoke", connection.id) : ""}${actions}</div>`;
}

export function computeDialog(modal, ctx) {
  const item = modal.item || {};
  if (modal.kind === "mock-node-new") return { title: "创建模拟节点", submit: "创建", fields:
    input("节点名称", "name", "模拟 GPU 节点", 'required maxlength="100"') +
    select("工作空间", "workspace_id", options(ctx.workspaces.map(space => [space.id, space.name]), ctx.workspace?.id), "required") +
    input("模拟 GPU 卡数", "gpu_count", 8, 'required type="number" min="1" max="8"') +
    input("每卡模拟显存 / MiB", "memory_mb", 8192, 'required type="number" min="1" max="131072"') +
    '<p class="live-help">仅用于模拟训练调度，不占用真实 GPU。</p>' };
  if (modal.kind === "enroll-new") return { title: "生成节点接入命令", submit: "生成", fields:
    input("节点名称", "name", "开发节点", 'required maxlength="100"') +
    select("工作空间", "workspace_id", options(ctx.workspaces.map(space => [space.id, space.name]), ctx.workspace?.id)) +
    select("部署方式", "platform", options([["windows", "Windows PowerShell"], ["linux", "Linux Shell"], ["docker", "Docker 镜像"]]), "data-enroll-platform") +
    input("主服务器地址", "controller_url", ctx.origin || "http://127.0.0.1:8000", 'required type="url"') +
    input("训练 Python", "training_python", "python", 'required maxlength="500"') +
    input("Worker 目录", "state_dir", "D:/model-training-worker", 'required maxlength="500"') +
    `<div class="field" data-image-field hidden><label for="worker-image">已构建的镜像</label><input id="worker-image" class="input" name="image" maxlength="300" /></div>` +
    (ctx.session.user.is_admin ? '<label class="check-item"><input type="checkbox" name="auto_approve" checked />连接后自动准入</label>' : tag("连接后等待管理员审核")) };
  if (modal.kind === "local-worker") return { title: "接入本机 Worker", submit: "启动并接入", fields:
    input("节点名称", "name", "本机 GPU 节点", 'required maxlength="100"') +
    select("工作空间", "workspace_id", options(ctx.workspaces.map(space => [space.id, space.name]), ctx.workspace?.id)) +
    select("训练环境", "runtime_id", options((ctx.data.runtime?.runtimes || []).filter(runtime => runtime.configured).map(runtime => [runtime.id, runtime.name]), "llm")) };
  if (modal.kind === "node-edit") return { title: "配置计算节点", fields: input("节点名称", "name", item.name, 'required maxlength="100"') +
    (ctx.session.user.is_admin ? (item.managed_mock ? "" : select("工作空间", "workspace_id", options(ctx.workspaces.map(space => [space.id, space.name]), item.workspace_id))) + '<label class="check-item"><input type="checkbox" name="approved" ' + (item.approved ? "checked" : "") + '/>审核准入</label>' : "") };
  if (["node-toggle", "node-revoke", "enrollment-revoke", "local-stop"].includes(modal.kind)) return { title: modal.kind === "local-stop" ? "停止本机 Worker" : modal.kind === "node-toggle" ? item.enabled ? "暂停接收新任务" : "恢复接收任务" : modal.kind === "node-revoke" ? item.managed_mock ? "退役模拟节点" : "撤销节点接入" : "撤销接入码", fields: `<div>${e(item.name || (modal.kind === "local-stop" ? "当前本机 Worker" : "当前接入申请"))}</div>`, submit: "确认" };
  return null;
}

export async function saveCompute(api, modal, form, ctx) {
  if (modal.kind === "mock-node-new") {
    const { data: node } = await api.request("/admin/mock-nodes", { method: "POST", body: {
      workspace_id: form.get("workspace_id"), name: String(form.get("name") || "").trim(),
      gpu_count: Number(form.get("gpu_count")), memory_mb: Number(form.get("memory_mb"))
    } });
    return { destination: nodeRoute(ctx, node) };
  }
  if (modal.kind === "enroll-new") {
    const body = Object.fromEntries(["name", "workspace_id", "platform", "controller_url", "training_python", "state_dir", "image"].map(key => [key, form.get(key)]));
    body.auto_approve = form.has("auto_approve");
    ctx.resourceConnection = (await api.request(ctx.session.user.is_admin ? "/admin/enrollments" : `/workspaces/${body.workspace_id}/enrollments`, { method: "POST", body })).data;
    return { destination: ctx.path + "?tab=connect" };
  }
  if (modal.kind === "local-worker") {
    ctx.resourceConnection = (await api.request("/admin/local-worker", { method: "POST", body: Object.fromEntries(form) })).data;
    ctx.resourceConnection.id = ctx.resourceConnection.enrollment_id;
    return { destination: ctx.path + "?tab=connect" };
  }
  if (modal.kind === "local-stop") { await api.request("/admin/local-worker/stop", { method: "POST" }); ctx.resourceConnection = null; return {}; }
  if (modal.kind === "node-edit") {
    const body = { name: form.get("name") };
    if (ctx.session.user.is_admin) {
      body.approved = form.has("approved");
      if (!modal.item.managed_mock) body.workspace_id = form.get("workspace_id");
    }
    await api.request(`/resources/nodes/${modal.item.id}`, { method: "PATCH", revision: modal.item.revision, body }); return {};
  }
  if (modal.kind === "node-toggle") { await api.request(`/resources/nodes/${modal.item.id}`, { method: "PATCH", revision: modal.item.revision, body: { enabled: !modal.item.enabled } }); return {}; }
  if (modal.kind === "node-revoke") { await api.request(`/resources/nodes/${modal.item.id}/revoke`, { method: "POST" }); return {}; }
  if (modal.kind === "enrollment-revoke") { await api.request(`/resources/enrollments/${modal.item.id}/revoke`, { method: "POST" }); ctx.resourceConnection = null; return {}; }
  return null;
}

export async function computeAction(action, id, { api, ctx, openModal, toast, load }) {
  const node = ctx.data.detail || ctx.data.data?.find(item => item.id === id);
  if (action === "node-config") { openModal("node-edit", node); return true; }
  if (action === "node-toggle" || action === "node-revoke") { openModal(action, node); return true; }
  if (action === "enrollment-revoke") { openModal(action, { id }); return true; }
  if (action === "node-probe") { await api.request(`/resources/nodes/${id}/probe`, { method: "POST" }); toast("已发送探测请求"); await load(); return true; }
  if (action === "copy-join") { await navigator.clipboard.writeText(ctx.resourceConnection.command); toast("已复制完整命令"); return true; }
  return false;
}
