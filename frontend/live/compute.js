import { badge, btn, can, card, date, dsMetaGrid, dsNodeCard, dsPageHeader, e, input, link, options, pager, progressBar, raw, sectionCard, select, table, tableBare, tag, toolbar } from "./components.js?v=stage60-4";
import { historyHtml } from './governance.js?v=stage60-4';
import { devicePurposes } from './labels.js?v=stage60-4';

export const isComputePage = path => ["/monitor", "/admin/resources"].includes(path);

export async function loadCompute(api, ctx, signal) {
  const admin = ctx.path === "/admin/resources";
  if (!admin && !ctx.workspace) return { data: [] };
  const base = admin ? "/admin/nodes" : `/workspaces/${ctx.workspace.id}/resources`;
  const query = new URLSearchParams({ page: ctx.page, page_size: 20, q: ctx.q, include_summary: "true" });
  for (const key of ["device_kind", "purpose"]) if (ctx.params.get(key)) query.set(key, ctx.params.get(key));
  const [nodes, runtime] = await Promise.all([
    api.request(`${base}?${query}`, { signal }),
    ctx.session.user.is_admin && ctx.session.access.actions.includes("resources.manage") ? api.request("/admin/worker-runtimes", { signal }) : null,
  ]);
  const detail = ctx.params.get("node") ? (await api.request(`/resources/nodes/${encodeURIComponent(ctx.params.get("node"))}`, { signal })).data : null;
  const connection = ctx.resourceConnection;
  let receipt;
  if (connection?.id) receipt = (await api.request(`/resources/enrollments/${connection.id}`, { signal })).data;
  const device = ctx.params.get('device') || detail?.devices[0]?.id;
  const history = detail && device ? (await api.request(`/resources/nodes/${detail.id}/history?device_id=${encodeURIComponent(device)}&hours=${encodeURIComponent(ctx.params.get('hours') || 24)}`, { signal })).data : null;
  return { ...nodes, runtime: runtime?.data, detail, connectionReceipt: receipt, history };
}

const nodeRoute = (ctx, node) => `${ctx.path}?node=${encodeURIComponent(node.id)}`;
// 设备利用率汇总（58-5）：按种类汇总已上报设备的平均利用率与内存/显存
// 占用比。平均利用率只计 metrics.utilization 已上报的设备，占用比只计
// 用量与总量均已上报的设备；两类均无上报时对应项为 null，不冒充 0。
// 设备口径与 deviceCards 一致：present 或已预留执行的设备才计入。
function kindUtilization(devices, kind) {
  const list = (devices || []).filter(device => device.kind === kind && (device.present || device.reserved_execution_id));
  if (!list.length) return null;
  const reported = list.filter(device => device.metrics?.utilization != null);
  const memReported = list.filter(device => device.metrics?.used_memory_mb != null && device.memory_mb);
  const avgUtil = reported.length ? Math.round(reported.reduce((sum, device) => sum + device.metrics.utilization, 0) / reported.length) : null;
  const memTotal = memReported.reduce((sum, device) => sum + device.memory_mb, 0);
  const memUsed = memReported.reduce((sum, device) => sum + device.metrics.used_memory_mb, 0);
  return { avgUtil, memPct: memTotal ? Math.round(memUsed / memTotal * 100) : null, memTotal: memReported.length ? memTotal : null };
}

// 节点级利用率条（58-5）：每类设备一行（平均利用率条 + 显存/内存占用比），
// 未上报显示“—”不冒充 0；节点上两类设备均无时不渲染。
function nodeUtilization(node) {
  const devices = (node.devices || []).filter(device => device.present || device.reserved_execution_id);
  const rows = [["cpu", "CPU", "内存"], ["cuda", "GPU", "显存"]].map(([kind, label, memLabel]) => {
    const stats = kindUtilization(devices, kind);
    if (!stats) return "";
    const util = stats.avgUtil == null ? "<strong>—</strong>" : `${progressBar(stats.avgUtil)}<strong>${stats.avgUtil}%</strong>`;
    const mem = stats.memPct == null ? `<span class="ds-node-util-mem">${memLabel} —</span>` : `<span class="ds-node-util-mem">${memLabel}占用 ${stats.memPct}%</span>`;
    return `<div class="ds-node-util-row"><span class="ds-node-util-kind">${label}</span>${util}${mem}</div>`;
  }).join("");
  return rows ? `<div class="ds-node-util">${rows}</div>` : "";
}

// 资源总览 hero 带（58-5，取代 56-5 的 statStrip 统计卡片行）：左侧大数字
// 主指标（在线节点 40px）+ 其余指标 24px 竖线分隔，右侧为 CPU/GPU 平均
// 利用率与显存/内存占用比可视化。数字 markup 与旧统计卡片行一致
// （compute.test.js 断言复用），失联占用大于 0 时主色高亮；利用率按当前
// 页设备统计，分页超过一页时注明口径。
function resourceHero(ctx, summary, nodes) {
  if (!summary) return "";
  const { nodes: nodeCounts, cpu, cuda } = summary;
  const disconnected = cpu.disconnected_occupied + cuda.disconnected_occupied;
  const allDevices = (nodes || []).flatMap(node => node.devices || []);
  const main = `<div class="ds-resource-hero-main"><a href="#${e(`${ctx.path}?tab=nodes`)}"><strong>${nodeCounts.online} / ${nodeCounts.total}</strong><span>在线节点</span></a></div>`;
  const items = [
    ["CPU 占用", `${cpu.occupied} / ${cpu.total}`, `${ctx.path}?tab=devices`, false],
    ["GPU 占用", `${cuda.occupied} / ${cuda.total}`, `${ctx.path}?tab=devices`, false],
  ];
  if (disconnected) items.push(["失联占用", String(disconnected), `${ctx.path}?tab=devices`, true]);
  const rest = items.map(([label, value, href, hot]) =>
    `<div class="ds-resource-hero-item${hot && Number(value) > 0 ? " is-active" : ""}"><a href="#${e(href)}"><span>${e(label)}</span><strong>${e(value)}</strong></a></div>`).join("");
  const utils = [["cpu", "CPU 平均利用率", "内存"], ["cuda", "GPU 平均利用率", "显存"]].map(([kind, label, memLabel]) => {
    const stats = kindUtilization(allDevices, kind);
    if (!stats) return "";
    const util = stats.avgUtil == null ? "<strong>—</strong>" : `${progressBar(stats.avgUtil)}<strong>${stats.avgUtil}%</strong>`;
    const mem = stats.memPct == null ? `<span class="ds-resource-hero-util-mem">${memLabel} —</span>` : `<span class="ds-resource-hero-util-mem">${memLabel}占用 ${stats.memPct}%</span>`;
    return `<div class="ds-resource-hero-util"><span>${label}</span>${util}${mem}</div>`;
  }).join("");
  const total = ctx.data.pagination?.total ?? (nodes || []).length;
  const pageSize = ctx.data.pagination?.page_size ?? (nodes || []).length;
  const note = total > pageSize ? `<span class="ds-resource-hero-utils-note">按当前页设备统计</span>` : "";
  const utilsBlock = utils || note ? `<div class="ds-resource-hero-utils">${utils}${note}</div>` : "";
  return `<section class="ds-resource-hero">${main}<div class="ds-resource-hero-rest">${rest}</div>${utilsBlock}</section>`;
}

// 单个节点卡片（56-5 口径，58-5 在元数据网格与设备卡片之间加节点级利用率条）。
function nodeCard(ctx, node, manage) {
  const gpuCount = (node.devices || []).filter(device => device.kind === "cuda" && device.present).length;
  const head = `<a class="entity-link" href="#${e(nodeRoute(ctx, node))}">${e(node.name)}</a>${badge(node.status)}${mockBadge(node)}`;
  const meta = dsMetaGrid([
    ["空间", e(ctx.workspaces.find(space => space.id === node.workspace_id)?.name || "—")],
    ["系统", e(node.inventory?.platform || "—")],
    ["GPU", String(gpuCount)],
    ["最近心跳", date(node.last_seen_at)],
  ]);
  return dsNodeCard(head, meta + nodeUtilization(node) + deviceCards((node.devices || []).filter(device => device.present || device.reserved_execution_id), node, ctx, manage),
    manage ? btn("配置", "node-config", node.id) + btn("探测", "node-probe", node.id) : "");
}

// 节点分组（58-5）：设备页节点按状态分两级——在线节点组在前、未在线节点
// 组在后，空组不渲染；组头给节点数与组平均利用率（未上报时省略）。
function nodeGroups(ctx, nodes, manage) {
  const groups = [["在线节点", nodes.filter(node => node.status === "在线"), true],
    ["未在线节点", nodes.filter(node => node.status !== "在线"), false]];
  return groups.filter(([, list]) => list.length).map(([label, list, online]) => {
    const devices = list.flatMap(node => node.devices || []);
    const utils = ["cpu", "cuda"].map(kind => kindUtilization(devices, kind)?.avgUtil).filter(value => value != null);
    const avg = utils.length ? Math.round(utils.reduce((sum, value) => sum + value, 0) / utils.length) : null;
    const head = `<div class="ds-node-group-head"><span class="ds-node-group-dot"></span><h2>${label}</h2><span class="ds-node-group-count">${list.length} 个节点</span>${avg == null ? "" : `<span class="ds-node-group-util">平均利用率 ${avg}%</span>`}</div>`;
    return `<section class="ds-node-group${online ? " is-online" : ""}">${head}${list.map(node => nodeCard(ctx, node, manage)).join("")}</section>`;
  }).join("");
}

function runtimeTag(device, node) {
  return device.kind === "cuda" ? node.inventory.runtime?.cuda_available ? "CUDA 就绪" : "CUDA 未就绪" : node.inventory.runtime?.torch_version ? "PyTorch" : "待配置";
}

// mock 节点判定（52-1，完整后端口径）：节点名以 mock- 开头，或任一设备型号
// 以 mock 前缀开头；与后端 resource_policies.node_is_mock / jobs.job_is_mock
// 同一口径。设备卡片本身已显示该型号，徽标只作节点级提醒。
export const hasMockDevice = node => (node.devices || []).some(device => typeof device.name === "string" && device.name.startsWith("mock"));
export const isMockNode = node => (typeof node.name === "string" && node.name.startsWith("mock-")) || hasMockDevice(node);
const mockBadge = node => isMockNode(node) ? badge("演示节点") : "";
// mock 节点未按约定命名（46-5）：上报了 mock 设备、节点名却不以 mock- 开头时，
// 详情页在演示节点徽标旁给一行提示；后端不强制改名、不拦截注册（42-5 约定口径不变）。
// 节点名缺失时同样提示（一定不符合 mock- 开头约定）。判定走 hasMockDevice，
// 否则节点名 mock- 开头时 isMockNode 恒真、提示永不触发。
const mockNameHint = node => hasMockDevice(node) && (typeof node.name !== "string" || !node.name.startsWith("mock-"))
  ? `<span class="live-note">该节点上报了演示设备，但节点名未按约定以 mock- 开头</span>` : "";
// 与 mockNameHint 对称的错配提示（46-5 残留，47-3）：节点名按约定以 mock- 开头、
// 但设备清单里没有任何 mock 前缀型号设备时，详情页给一行提示（可能是误命名或
// mock 开关未打开）；后端不强制改名、不拦截注册（42-5 约定口径不变）。
// 设备清单缺失/为空时同样提示（一定没有 mock 前缀型号设备）。
// 判定走 hasMockDevice，否则节点名 mock- 开头时 isMockNode 恒真、提示永不触发。
const mockDeviceHint = node => typeof node.name === "string" && node.name.startsWith("mock-") && !hasMockDevice(node)
  ? `<span class="live-note">该节点名以 mock- 开头，但未上报演示设备，可能是误命名或 mock 开关未打开</span>` : "";
// 混合设备提示（47-3 残留，48-2）：节点同时上报 mock 前缀型号设备与真实设备
// 时，详情页在演示节点徽标旁给一行提示（可能是 mock 节点误接了真实设备或真实
// 节点开了 mock 开关）；只在详情页出现，设备页与计算节点表不加；后端不强制
// 改名、不拦截注册（42-5 约定口径不变）。设备型号缺失/非字符串时既不算 mock
// 也不算真实（与 hasMockDevice 同一口径）。判定走 hasMockDevice，否则仅名
// mock- 开头、无 mock 设备的节点会被误判为混合节点。
const mockMixedHint = node => hasMockDevice(node) && (node.devices || []).some(device => typeof device.name === "string" && !device.name.startsWith("mock"))
  ? `<span class="live-note">该节点既有演示设备又有真实设备，可能是 mock 节点误接了真实设备或真实节点开了 mock 开关</span>` : "";

// 设备卡片：名称 + 状态徽标、类型/用途/运行时标签、利用率与显存/内存用量条；
// 未上报利用率或用量时显示横线，不冒充 0。
function deviceCards(devices, node, ctx, manage) {
  return `<div class="device-cards">${devices.map(device => {
    const util = device.metrics?.utilization;
    const used = device.metrics?.used_memory_mb;
    // 60-2：当前温度取该设备最新采样点的 temperature_c，与 57-4 历史
    // 时间线同一来源（inventory 随心跳上报）；缺失为 null，不编造。
    const temp = device.metrics?.temperature_c;
    const tempValue = Number.isFinite(temp) ? temp : null;
    const memLabel = device.kind === "cuda" ? "显存" : "内存";
    const memPct = used != null && device.memory_mb ? Math.round(used / device.memory_mb * 100) : null;
    const canManage = (ctx.session.user.is_admin && manage) || (can(ctx, "members.manage") && node.workspace_id === ctx.workspace?.id);
    const actions = canManage
      ? btn("配置策略", "gov-device-policy", device.id) + (ctx.session.user.is_admin && manage && device.reserved_execution_id ? btn("执行核查", "gov-review", device.reserved_execution_id) : "")
      : "";
    return `<article class="device-card"><div class="device-card-head"><h3>${e(device.name)}</h3>${badge(device.status)}</div>` +
      `<div class="device-card-tags">${tag(device.kind === "cuda" ? "GPU" : "CPU")}${tag(devicePurposes[device.purpose] || devicePurposes.shared)}${tag(runtimeTag(device, node))}${device.reserved_execution_id ? tag("已预留执行") : ""}</div>` +
      (device.hardware_id ? `<div class="device-card-id live-break">${e(device.hardware_id)}</div>` : "") +
      `<div class="device-card-meter"><span>利用率</span><strong>${util == null ? "—" : `${util}%`}</strong></div>` +
      (util == null ? "" : progressBar(Math.max(0, Math.min(100, util)))) +
      `<div class="device-card-meter"><span>${memLabel}</span><strong>${used != null ? `${used} / ${device.memory_mb} MiB` : `${device.memory_mb} MiB`}</strong></div>` +
      (memPct == null ? "" : progressBar(memPct)) +
      // 60-2：设备卡片在利用率/显存用量之外增加当前温度一行。GPU 设备
      // 缺失温度时显示“—”不编造；CPU 设备不报温度时不渲染该行。条形走
      // progressBar、超 100°C 夹到顶格，数值与悬停仍按实值显示（与
      // 57-4 历史时间线口径一致：数值一位小数 + °C）。
      (device.kind === "cuda" || tempValue != null
        ? `<div class="device-card-meter"><span>当前温度</span><strong${tempValue == null ? "" : ` title="${tempValue.toFixed(1)}°C"`}>${tempValue == null ? "—" : `${tempValue.toFixed(1)}°C`}</strong></div>` +
          (tempValue == null ? "" : progressBar(tempValue))
        : "") +
      (actions ? `<div class="device-card-foot live-row-actions">${actions}</div>` : "") + `</article>`;
  }).join("")}</div>`;
}

export function renderCompute(ctx) {
  const admin = ctx.path === "/admin/resources";
  const tab = ctx.params.get("tab") || "devices";
  const manage = ctx.session.user.is_admin ? ctx.session.access.actions.includes("resources.manage") : can(ctx, "resources.manage");
  const nodes = ctx.data.data || [];
  const actions = manage ? btn("生成接入命令", "modal", "enroll-new", "primary", !ctx.workspace) +
    (ctx.data.runtime?.local_enabled ? btn("接入本机", "modal", "local-worker", "secondary", !ctx.workspace) + btn("停止本机 Worker", "modal", "local-stop") : "") : "";
  if (ctx.data.detail) return renderNode(ctx, ctx.data.detail, manage);
  let content = "";
  if (tab === "connect") content = renderConnection(ctx, actions);
  else if (tab === "nodes") {
    const headings = ["节点", "空间", "操作系统", "GPU", "状态", "最近心跳", "操作"];
    const rows = nodes.map(node => [
      raw(link(node.name, nodeRoute(ctx, node))), ctx.workspaces.find(space => space.id === node.workspace_id)?.name || "—", node.inventory.platform,
      node.devices.filter(device => device.kind === "cuda" && device.present).length, raw(badge(node.status) + mockBadge(node)), date(node.last_seen_at),
      manage ? raw(btn("配置", "node-config", node.id) + btn("探测", "node-probe", node.id)) : "—",
    ]);
    const emptyText = (ctx.q || ["device_kind", "purpose"].some(key => ctx.params?.get(key))) ? "没有符合筛选条件的计算节点" : "暂无计算节点";
    content = nodes.length
      ? `<div class="ds-resource-table">${sectionCard("计算节点", tableBare(headings, rows), "", false)}</div>`
      : table(headings, [], emptyText);
    content += pager(ctx.data.pagination, "个节点");
  } else content = nodes.length ? nodeGroups(ctx, nodes, manage) + pager(ctx.data.pagination, "个节点") : `<div class="empty-state"><h3>尚未接入计算节点</h3>${actions}</div>`;
  const filters = `<select class="select filter-select" data-query-filter="device_kind" aria-label="设备类型">${options([["", "全部设备"], ["cpu", "CPU"], ["cuda", "GPU"]], ctx.params.get("device_kind") || "")}</select>` +
    `<select class="select filter-select" data-query-filter="purpose" aria-label="设备用途">${options([["", "全部用途"], ...Object.entries(devicePurposes)], ctx.params.get("purpose") || "")}</select>`;
  const total = ctx.data.pagination?.total ?? nodes.length;
  return dsPageHeader(admin ? "资源管理" : "资源监控", `共 ${total} 个计算节点`, actions) +
    `<div class="tabs">${[["devices", "设备"], ["nodes", "计算节点"], ["connect", "接入新节点"]].map(([key, label]) => `<a class="tab ${tab === key ? "active" : ""}" href="#${ctx.path}?tab=${key}">${label}</a>`).join("")}</div>` +
    (tab === "connect" ? "" : resourceHero(ctx, ctx.data.summary, nodes) + `<div class="ds-filter-bar">${toolbar(ctx.q, filters, "搜索节点")}</div>`) + content;
}

function renderNode(ctx, node, manage) {
  const actions = manage ? btn("配置", "node-config", node.id) + '<a class="btn btn-secondary" href="/api/worker/v1/bundle" download="worker.pyz">下载 Worker</a>' + btn("重新探测", "node-probe", node.id) + btn(node.enabled ? "暂停接收" : "恢复接收", "node-toggle", node.id) + btn("撤销接入", "node-revoke", node.id, "danger") : "";
  // 58-5：未探测节点可能没有 inventory/devices，详情页直接取会崩（22-1
  // 只覆盖了列表页）；此处兜底为空对象/空数组，缺失字段显示“—”。
  const inventory = node.inventory || {};
  const runtime = inventory.runtime || {};
  const subtitle = [inventory.hostname, inventory.platform].filter(Boolean).join(" · ");
  return `<div class="breadcrumb"><a href="#${ctx.path}">计算节点</a><span>/</span><span>${e(node.name)}</span></div>` + dsPageHeader(node.name, subtitle, actions) +
    `<div class="live-detail-meta">${badge(node.status)}${mockBadge(node)}${mockNameHint(node)}${mockDeviceHint(node)}${mockMixedHint(node)}${node.probe_request_id ? tag("探测处理中") : ""}</div>` +
    dsMetaGrid([["主机", e(inventory.hostname || "—")], ["系统", e(inventory.platform || "—")], ["CPU 线程", e(inventory.cpu_count || "—")],
      ["内存", inventory.memory_mb ? `${inventory.memory_mb} MiB` : "—"], ["最近心跳", date(node.last_seen_at)], ["最近探测", date(node.last_inventory_at)],
      ["PyTorch", e(runtime.torch_version || "未安装")], ["CUDA", e(runtime.cuda_version || "—")], ['Worker 状态', tag(runtime.execution_contract_version >= 1 ? '已就绪' : '需升级')], ["执行槽位", e(node.slots ?? "—")], ["工作空间", e(ctx.workspaces.find(space => space.id === node.workspace_id)?.name || "—")]]) +
    nodeUtilization(node) +
    sectionCard("设备清单", deviceCards(node.devices || [], node, ctx, manage), "", false) +
    `<div class="heading-actions console-section-actions console-history-filters"><select class="select" data-query-filter="device" aria-label="监控设备">${options((node.devices || []).map(device => [device.id, device.name]), ctx.data.history?.device_id)}</select><select class="select" data-query-filter="hours" aria-label="监控时段">${options([[1, '近1小时'], [6, '近6小时'], [24, '近24小时'], [168, '近7天']], ctx.params.get('hours') || 24)}</select></div>` + historyHtml(ctx.data.history, (node.devices || []).find(device => device.id === ctx.data.history?.device_id)?.kind) +
    (inventory.errors?.length ? sectionCard("探测结果", `<div class="live-permissions">${inventory.errors.map(tag).join("")}</div>`, "", false) : "");
}

function renderConnection(ctx, actions) {
  const connection = ctx.resourceConnection;
  if (!connection) return `<div class="live-pending">${actions}${tag("等待生成接入命令")}</div>`;
  const receipt = ctx.data.connectionReceipt;
  const status = receipt?.status || (connection.node_id ? "已接入" : "正在启动");
  return sectionCard("连接状态", `<div class="live-detail-meta">${connection.expires_at ? tag(`有效至 ${date(connection.expires_at)}`) : ""}${receipt?.node_id || connection.node_id ? `<a class="entity-link" href="#${ctx.path}?node=${e(receipt?.node_id || connection.node_id)}">查看节点</a>` : ""}</div>` +
    (connection.display_command ? card(`<div class="card-header"><h2>执行命令</h2>${btn("复制完整命令", "copy-join")}</div><pre class="template-preview compute-command">${e(connection.display_command)}</pre>`) : "") +
    `<div class="heading-actions heading-actions-spaced">${connection.id && status === "等待连接" ? btn("撤销接入码", "enrollment-revoke", connection.id) : ""}${actions}</div>`, badge(status), false);
}

export function computeDialog(modal, ctx) {
  const item = modal.item || {};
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
    (ctx.session.user.is_admin ? select("工作空间", "workspace_id", options(ctx.workspaces.map(space => [space.id, space.name]), item.workspace_id)) + '<label class="check-item"><input type="checkbox" name="approved" ' + (item.approved ? "checked" : "") + '/>审核准入</label>' : "") };
  if (["node-toggle", "node-revoke", "enrollment-revoke", "local-stop"].includes(modal.kind)) return { title: modal.kind === "local-stop" ? "停止本机 Worker" : modal.kind === "node-toggle" ? item.enabled ? "暂停接收新任务" : "恢复接收任务" : modal.kind === "node-revoke" ? "撤销节点接入" : "撤销接入码", fields: `<div>${e(item.name || (modal.kind === "local-stop" ? "当前本机 Worker" : "当前接入申请"))}</div>`, submit: "确认" };
  return null;
}

export async function saveCompute(api, modal, form, ctx) {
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
    if (ctx.session.user.is_admin) Object.assign(body, { workspace_id: form.get("workspace_id"), approved: form.has("approved") });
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
