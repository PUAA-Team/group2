// 展示与智能解释共用执行事件序号，不能把过滤后的数组下标传给后端。
export function logRows(events) {
  return events.filter(event => event.type === "log").map(({ seq, payload, created_at }) => {
    const level = ["WARN", "ERROR"].includes(payload.level) ? payload.level : "INFO";
    const timestamp = new Date(payload.time || created_at);
    const time = Number.isFinite(timestamp.getTime()) ? timestamp.toLocaleTimeString("zh-CN", { hour12: false }) : "—";
    return { seq, time, level, text: String(payload.message ?? "") };
  });
}

export function filterLogs(rows, level, query) {
  const q = query.trim().toLowerCase();
  return rows.filter(row => (!level || row.level === level) && (!q || String(row.seq) === q.replace(/^#/, "") ||
    row.text.toLowerCase().includes(q) || row.time.includes(q)));
}

export function highlight(text, query) {
  const term = query.trim().toLowerCase();
  const fragments = [];
  let start = 0, pos;
  while (term && (pos = text.toLowerCase().indexOf(term, start)) >= 0) {
    fragments.push(text.slice(start, pos), text.slice(pos, pos + term.length));
    start = pos + term.length;
  }
  fragments.push(text.slice(start));
  return fragments;
}

export function diagnoseLogs(rows, job) {
  const issues = rows.filter(r => r.level === "ERROR" || r.level === "WARN");
  function finding(title, detail, steps, evidence = issues, tone = "warn") {
    return { title, detail, steps, tone, evidence: evidence.slice(-6).map(row => row.seq) };
  }
  if (job.status === "queued") {
    const reason = job.queue_reason || "等待调度";
    const steps = reason.includes("兼容") ? ["检查 Worker 的训练器、Python 依赖和执行协议版本。", "核对任务类型与设备授权。"]
      : ["核对工作空间的可用设备、并发额度和节点状态。"];
    return finding("任务尚未开始", reason, steps);
  }
  const errors = rows.filter(r => r.level === "ERROR");
  const oom = rows.filter(r => /out of memory|内存不足|显存不足|OUT_OF_MEMORY/i.test(r.text));
  if (oom.length || job.result?.failure_code === "OUT_OF_MEMORY") {
    const gpu = job.device_kind === "cuda" || oom.some(r => /cuda|显存/i.test(r.text));
    const batch = Number(job.config?.batch_size);
    return finding(gpu ? "GPU 显存不足" : "内存不足", "训练过程中可用内存无法满足分配请求。",
      [batch > 1 ? `可将 Batch Size 从 ${batch} 调到 ${Math.floor(batch / 2)}，用短训练验证。` : "检查输入长度或图像尺寸，降低单个样本的内存占用。",
        gpu ? "核对同一 GPU 上其他任务的显存占用。" : "核对节点可用内存和并发任务。"], oom, "error");
  }
  const invalid = rows.filter(r => /非有限值|\b(?:nan|inf(?:inity)?)\b/i.test(r.text));
  if (invalid.length) return finding("出现非有限数值", "检测到异常数值，无法据此判断模型是否收敛。",
    ["检查输入数据和归一化结果。", "核对学习率与梯度，必要时降低学习率。"], invalid, "error");
  if (job.status === "failed" || errors.length) {
    const detail = errors.at(-1)?.text || job.error || "未收到具体错误信息";
    const steps = /输入传输|数据集为空/.test(detail) ? ["检查数据版本是否可读，确认样本数量和文件校验结果。"]
      : /产物上传/.test(detail) ? ["检查存储额度、模型文件格式和节点连接。"]
      : /模型加载/.test(detail) ? ["核对模型版本、权重格式和训练器依赖。"] : ["核对失败前的日志，必要时请节点负责人查看执行记录。"];
    return finding(job.status === "failed" ? "训练失败" : "检测到错误", detail, steps, errors, "error");
  }
  const epochs = rows.map(r => ({ ...r, loss: Number(r.text.match(/\bloss=([^\s]+)/)?.[1]),
    val: Number(r.text.match(/\bval_loss=([^\s]+)/)?.[1]) })).filter(r => Number.isFinite(r.loss) && Number.isFinite(r.val)).slice(-4);
  if (epochs.length === 4 && epochs.slice(1).every((r, i) => r.val > epochs[i].val && r.loss < epochs[i].loss)) {
    return finding("验证损失持续上升", "连续三轮训练损失下降、验证损失上升，可能出现过拟合。",
      ["检查验证集大小和类别分布。", "比较较早轮次的验证表现。"], epochs);
  }
  if (["stopped", "cancelled"].includes(job.status)) return finding("训练已停止", "本次执行已结束。", [], issues, "normal");
  if (issues.length) return finding("检测到警告", issues.at(-1).text, ["核对警告前后的日志及后续执行状态。"]);
  if (!rows.length) return finding("暂无日志", "尚未收到训练器上报的日志。", [], [], "normal");
  return finding(job.status === "succeeded" ? "训练已完成" : "暂未检测到异常", `已检查 ${rows.length} 条日志。`, [], [], "normal");
}
