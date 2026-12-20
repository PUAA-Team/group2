import { can, date, e, link, options, raw, select, table } from "./components.js?v=stage20a-2";

function source(version, ctx) {
  const ref = version.source_ref || "";
  if (ref.startsWith("artifact://")) {
    return can(ctx, "training.read") ? raw(link("训练产物", "/runs/" + encodeURIComponent(ref.slice("artifact://".length)))) : "训练产物";
  }
  if (ref.startsWith("upload://")) return "上传权重";
  return ref || "—";
}

export function versionDialog({ item }, ctx) {
  const { versions, left, right } = item;
  const choices = versions.map(v => [v.id, v.version]);
  const pair = [left, right].map(id => versions.find(v => v.id === id));
  const [a, b] = pair;
  const equal = a.sha256 && b.sha256 ? a.sha256 === b.sha256 : null;
  const verdict = equal == null ? "缺少 SHA256，无法确认权重是否相同" : equal ? "权重文件相同" : "权重文件不同";
  const query = new URLSearchParams({ status: "succeeded" });
  for (const version of pair) query.append("model_version_id", version.id);
  const row = (title, get) => [title, ...pair.map(get)];
  const fields = `<div class="live-field-grid">${select("基准版本", "left", options(choices, left), "data-version-choice")}${select("对比版本", "right", options(choices, right), "data-version-choice")}</div>` +
    `<div class="section-heading"><h2>${verdict}</h2></div><div class="version-diff">` +
    table(["属性", a.version, b.version], [
      row("来源", version => source(version, ctx)), row("登记时间", v => date(v.created_at)),
      row("状态", v => v.status === "available" ? "可训练" : "已登记"),
      row("文件大小", v => v.size_bytes == null ? "—" : `${v.size_bytes.toLocaleString("zh-CN")} 字节`),
      row("SHA256", v => v.sha256 ? raw(`<code>${e(v.sha256)}</code>`) : "—")
    ]) + "</div>" +
    (can(ctx, "training.read") ? `<div class="heading-actions version-evaluations"><a class="btn btn-primary" href="#/evaluation?${e(query.toString())}">查看这两个版本的已完成评估</a></div>` : "");
  return { title: "对比版本", fields, wide: true, readOnly: true };
}

export async function openVersionComparison(api, ctx, openModal) {
  const epoch = ctx.epoch, model = ctx.data.item;
  const versions = await api.all(`/workspaces/${ctx.workspace.id}/models/${model.id}/versions`);
  if (ctx.epoch !== epoch || ctx.ui.modal) return;
  if (versions.length < 2) throw new Error("至少需要两个模型版本");
  const available = versions.filter(row => row.status === "available");
  const pair = available.length >= 2 ? available : versions;
  openModal("version-compare", { versions, left: pair.at(-2).id, right: pair.at(-1).id });
}

export function updateVersionChoice(target, ctx, render) {
  const item = ctx.ui.modal.item, side = target.name, other = side === "left" ? "right" : "left";
  if (item[other] === target.value) item[other] = item[side];
  item[side] = target.value;
  render();
  document.querySelector(`[data-version-choice][name="${side}"]`)?.focus({ preventScroll: true });
}

export function performanceCell(key, value, base, formatted) {
  if (!Number.isFinite(value) || !Number.isFinite(base) || ["samples", "response_tokens"].includes(key)) return formatted;
  const accuracy = key === "accuracy";
  const diff = (value - base) * (accuracy ? 100 : 1);
  const digits = accuracy ? 2 : key === "error_sample_count" ? 0 : 4;
  const magnitude = Math.abs(diff).toFixed(digits);
  const better = ["accuracy", "macro_f1"].includes(key) ? diff > 0 : diff < 0;
  const label = Number(magnitude) === 0 ? (diff === 0 ? "持平" : "变化小于显示精度") :
    `${diff > 0 ? "+" : "−"}${magnitude}${accuracy ? " 个百分点" : ""}`;
  const state = !Number(magnitude) ? "equal" : better ? "better" : "worse";
  const hint = state === "equal" ? label : better ? "改善" : "下降";
  return raw(`${formatted}<span class="metric-delta delta-${state}" title="${hint}">${label}</span>`);
}
