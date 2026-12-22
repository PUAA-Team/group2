import { explainFailure } from "./training-diagnosis.js?v=stage22a-sample-scroll-2";

// Prepare is local only. Never call confirm until the user sees this exact preview.
export async function prepareAgentQuestion(api, requests, selected, question, signal) {
  const { data } = await api.request(requests, { method: "POST", signal,
    body: { purpose: "agent", question, connection_id: selected.id } });
  if (signal.aborted) return;
  if (!sameConnection(data.preview.connection, selected))
    throw new Error("模型连接已变更。本次未发送，请重新打开助手刷新连接。");
  return { id: data.id, digest: data.input_digest, expires: data.expires_at, preview: data.preview, question };
}

function sameConnection(a, b) {
  return a && b && a.id === b.id && a.model === b.model && a.endpoint === b.endpoint;
}

export async function confirmAgentQuestion(api, requests, prepared, selected, question, signal, now = Date.now()) {
  if (signal.aborted) return;
  if (!sameConnection(prepared.preview.connection, selected) || prepared.question !== question
      || !prepared.digest || !(Date.parse(prepared.expires) > now))
    throw new Error("预览已变化或过期，本次未发送。请重新生成外发预览。");
  await api.request(requests + "/" + encodeURIComponent(prepared.id) + "/confirm", {
    method: "POST", signal, body: { input_digest: prepared.digest },
  });
}

export const toolNames = {
  recent: "最近的训练", active: "未结束的训练", failed: "失败诊断", queued: "排队原因",
  succeeded: "已完成的训练", resources: "训练资源", detail: "单项诊断",
  datasets: "可用数据版本", models: "模型版本", evaluations: "实验评估", services: "推理服务",
  workspace: "当前工作空间", members: "空间成员与角色", users: "本空间用户状态", permissions: "我的有效权限",
  local_import: "本地导入", hf_import: "Hugging Face 导入", data_process: "数据处理",
  manage_members: "成员和权限管理", manage_users: "平台用户管理", manage_workspace: "空间管理",
};
const statuses = {
  ready: "已就绪", draft: "草稿", queued: "排队中", preparing: "准备中", running: "运行中",
  stopping: "停止中", stopped: "已停止", cancelled: "已取消", succeeded: "已完成", failed: "失败",
};

function countNumber(value) {
  const index = "零一二三四五六七八九十".indexOf(value);
  return value === "两" ? 2 : index >= 0 ? index : Number(value);
}

export function planQuestion(text, previous = [], currentId = "") {
  const q = text.trim().toLowerCase();
  const count = q.match(/(\d+|[一二三四五六七八九十两])\s*(?:个|条|次|项|份)/)?.[1];
  const limit = count ? Math.min(10, Math.max(1, countNumber(count))) : 5;
  if (/(?:预览|核对)提交/.test(q)) return { tool: "reviewSubmission" };
  if (/删除|停止|终止|取消|提交|重跑|重启|执行命令|改密码|撤销成员|创建用户|授予角色|改权限/.test(q) && !/如何|怎么|怎样/.test(q)) return { tool: "blocked" };
  if (/实验流程|实验向导|完整实验|从数据到模型|端到端实验|实验工作流/.test(q)
      || (/(?:训练|微调)/.test(q) && /评估|报告/.test(q) && /导入|跑|完成|帮我|然后/.test(q)))
    return { tool: "workflow" };
  if (/hugging.?face|\bhf\b|hf导入/.test(q)) return { tool: "hf_import", limit };
  if (/本地导入|导入数据|上传数据/.test(q)) return { tool: "local_import", limit };
  if (/数据处理|清洗数据|数据增强/.test(q)) return { tool: "data_process", limit };
  if (/管理.*(?:成员|权限)|成员管理|权限管理/.test(q)) return { tool: "manage_members", limit };
  if (/用户管理|账号管理/.test(q)) return { tool: "manage_users", limit };
  if (/空间管理|管理.*空间/.test(q)) return { tool: "manage_workspace", limit };
  if (/我.*权限|有效权限/.test(q)) return { tool: "permissions", limit };
  if (/查看.*用户|用户状态|用户列表/.test(q)) return { tool: "users", limit };
  if (/成员|角色/.test(q)) return { tool: "members", limit };
  if (/工作空间|当前空间/.test(q) && !/训练|模型|数据集|评估|推理|资源/.test(q)) return { tool: "workspace", limit };
  if (/填表|配置|参数|学习率|批量|轮数|batch|epoch|learning_rate|\blr\b|短训练|试跑|快速验证|新建训练|创建训练/.test(q) && !/失败|诊断/.test(q)) return { tool: "configure" };
  const ordinal = q.match(/第\s*(\d+|[一二三四五六七八九十两])/);
  if (ordinal || /这个|当前任务|当前训练|这条|刚才那个|它为什么|怎么修/.test(q)) {
    const id = ordinal ? previous[countNumber(ordinal[1]) - 1]?.id : currentId || previous[0]?.id;
    return id ? { tool: "detail", job_id: id, limit: 1 } : { tool: "unknownJob" };
  }
  if (/评估|混淆矩阵|错误样本/.test(q)) return { tool: "evaluations", limit };
  if (/推理服务|在线服务|服务部署|推理调用/.test(q)) return { tool: "services", limit };
  if (/数据集|数据版本|训练数据/.test(q) && !/标注/.test(q)) return { tool: "datasets", limit };
  if (/模型版本|模型仓库|可选模型|模型产物/.test(q)) return { tool: "models", limit };
  if (/排队|等待|调度|卡住/.test(q)) return { tool: "queued", limit };
  if (/失败|诊断|报错|异常|oom|显存不足|内存不足/.test(q)) return { tool: "failed", limit };
  if (/节点|资源|显卡|gpu|cpu|设备/.test(q)) return { tool: "resources", limit };
  if (/已完成|成功|产物/.test(q)) return { tool: "succeeded", limit };
  if (/最近|历史|所有|全部/.test(q)) return { tool: "recent", limit };
  if (/标注/.test(q)) return { tool: "annotation" };
  if (/日志/.test(q)) return { tool: "logs" };
  if (/任务|训练|运行|进行中|作业/.test(q)) return { tool: "active", limit };
  return { tool: "help" };
}

export function describeQuery(data) {
  const { rows, total, tool } = data;
  const scope = { resources:"当前空间可用于训练的授权节点", datasets:"当前空间的可用数据版本",
    models:"当前空间的未归档模型版本", evaluations:"本人在当前空间创建的评估", services:"本人在当前空间创建的服务" }[tool]
    || "当前空间中本人创建的训练";
  const trace = { name: toolNames[tool], scope, time: data.observed_at, count: rows.length, total };
  if (!rows.length) return { trace, text: tool === "detail" ? "未找到本人可查询的这项训练。" :
    tool === "resources" ? "当前没有授权给你的训练设备。" : "当前范围内没有符合条件的记录。", rows: [] };
  if (tool === "resources") {
    const sum = (key, mock) => rows.filter(row => Boolean(row.mock) === mock)
      .reduce((n, row) => n + row[key], 0);
    const simulated = rows.some(row => row.mock)
      ? "；模拟 GPU " + sum("idle_gpu", true) + " / " + sum("gpu", true) + " 张（不用于真实训练）" : "";
    return { trace, text: "共 " + total + " 个授权节点。所列 " + rows.length + " 个节点中，真实空闲 GPU " +
      sum("idle_gpu", false) + " / " + sum("gpu", false) + " 张" + simulated +
      "。实际分配还取决于工作空间授权、节点与训练环境。", rows };
  }
  const info = total > rows.length ? "找到 " + total + " 项，列出最近 " + rows.length + " 项。" : "共 " + total + " 项。";
  if (tool === "datasets" || tool === "models")
    return { trace, text: toolNames[tool] + " · " + info, rows: rows.map(row => ({ ...row, asset: tool })) };
  const jobs = rows.map(job => ({ ...job, state: statuses[job.status] || job.status,
    diagnosis: job.kind === "train" && job.status === "failed" ? explainFailure(job) : null }));
  const batch = jobs.filter(job => job.diagnosis?.batch).length;
  return { trace, text: toolNames[tool] + " · " + info + (batch ? "其中 " + batch + " 项可尝试减小批量。" : ""), rows: jobs };
}

/** @type {Array<[string, string, RegExp, number, number]>} */
const fields = [
  ["batch_size", "批量", /(?:batch(?:[ _-]?size)?|批量(?:大小)?)\s*(?:为|设为|改为|调到|=|到)?\s*(-?[\d.e+-]+)/i, 1, 64],
  ["epochs", "轮数", /(?:epochs?|轮数)\s*(?:为|设为|改为|调到|=|到)?\s*(-?[\d.e+-]+)/i, 1, 100],
  ["learning_rate", "学习率", /(?:学习率|learning_rate|lr)\s*(?:为|设为|改为|调到|=|到)?\s*(-?[\d.e+-]+)/i, 0.000001, 1],
];

export function proposeConfig(text, draft) {
  const edits = [];
  for (const [field, label, pattern, min, max] of fields) {
    const match = text.match(pattern);
    if (!match) continue;
    const value = Number(match[1]);
    if (!Number.isFinite(value) || value < min || value > max || (field !== "learning_rate" && !Number.isInteger(value)))
      throw new Error(label + "超出范围或格式不正确，请填写 " + min + " 到 " + max + " 之间的" + (field === "learning_rate" ? "数值" : "整数"));
    edits.push({ field, label, value, before: draft.values[field] });
  }
  if (!edits.length) {
    const batch = draft.values.batch_size;
    if (/(降低|减小|减少|节省).*(显存|内存|批量|batch)|(?:批量|batch).*减半/i.test(text)) {
      if (batch <= 1) throw new Error("批量已为 1，请检查设备容量或调整模型。");
      edits.push({ field: "batch_size", label: "批量", before: batch, value: Math.floor(batch / 2) });
    } else if (/短训练|快速验证|试跑/.test(text)) {
      edits.push({ field: "epochs", label: "轮数", before: draft.values.epochs, value: 1 });
    } else {
      throw new Error("请说明期望的批量、轮数或学习率，例如“批量设为 4，轮数设为 2”。也可以要求短训练配置。");
    }
  }
  const changes = edits.filter(edit => edit.before !== edit.value);
  if (!changes.length) throw new Error("当前配置已经符合建议，无需修改。");
  return { changes, snapshot: JSON.stringify(draft.values) };
}

export function applyConfig(proposal, original, current) {
  if (!original || original !== current || proposal.snapshot !== JSON.stringify(current.values))
    throw new Error("表单已变化，请按当前配置重新生成建议。");
  for (const edit of proposal.changes) current.values[edit.field] = edit.value;
  current.dirty = true;
  current.templateId = "";
}

const experimentSteps = [
  { label: "导入数据", path: "/datasets/new", requires: ["datasets.write"] },
  { label: "浏览数据", path: "/datasets", requires: ["datasets.read"] },
  { label: "选择模型", path: "/models", requires: ["models.read"] },
  { label: "配置训练", path: "/train/new", requires: ["training.write", "datasets.read", "models.read"] },
  { label: "监控训练", path: "/runs", requires: ["training.read"] },
  { label: "查看评估", path: "/evaluation", requires: ["training.read"] },
  { label: "查看推理服务", path: "/services", requires: ["services.read"] },
];

export function allowedExperimentSteps(actions) {
  return experimentSteps.filter(step => step.requires.every(action => actions.includes(action)));
}

export function experimentRowLinks(row, actions) {
  if (!row.id) return [];
  const link = (label, path) => ({ label, path });
  const id = encodeURIComponent(row.id);
  if (row.asset) {
    const links = [link("查看版本", "/" + row.asset + "/" + id)];
    if (row.training_ready && row.version_id && actions.includes("training.write") &&
        actions.includes("datasets.read") && actions.includes("models.read"))
      links.push(link("去训练向导", "/train/new?" + new URLSearchParams({
        [row.asset === "models" ? "model_version" : "dataset_version"]: row.version_id,
      })));
    return links;
  }
  if (row.kind === "evaluate")
    return [link("查看评估结果", "/runs/" + id)];
  if (row.kind === "service")
    return [link(row.status === "ready" ? "打开服务与调用测试" : "查看服务", "/runs/" + id)];
  return [link(row.diagnosis ? "查看日志" : row.has_output_model ? "查看产物与后续操作" : "查看任务",
    "/runs/" + id + (row.diagnosis ? "?tab=logs" : ""))];
}

export function downstreamDraft(kind, job, options, actions) {
  const action = kind === "evaluate" ? "training.write" : kind === "service" ? "services.write" : "";
  if (!action || !actions.includes(action) || !job || job.kind !== "train" || job.mock || job.status !== "succeeded" ||
      !job.output_model_version_id ||
      !options?.models?.some(model => model.id === job.output_model_version_id && model.status === "available")) return null;
  return { kind, model_version_id: job.output_model_version_id, dataset_version_id: "",
    device_kind: job.device_kind, assistant_draft: true };
}
