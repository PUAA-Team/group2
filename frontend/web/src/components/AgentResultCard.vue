<script setup lang="ts">
import { navigate } from "@/stores/app";

export type AgentCard = {
  kind: "datasets" | "dataset_assets" | "models" | "jobs" | "results" | "comparison" | "platform";
  title?: string; page?: number; total?: number; code?: string; match?: string;
  rows: { ref: string; title: string; path: string; kind?: string; status?: string; task_type?: string;
    device?: string; mock?: boolean; version?: number; versions?: number; version_label?: string; partition?: string; samples?: number; basis?: string;
    metrics?: Record<string, number>; deltas?: Record<string, number>;
    artifact_ready?: boolean; detail?: string; advice?: string }[];
};
const props = defineProps<{ card: AgentCard }>();
const tasks: Record<string, string> = {text_classification: "文本分类", text_multilabel: "文本多标签", image_classification: "图像分类", llm_sft: "大语言模型微调"};
const kinds: Record<string, string> = {train: "训练", evaluate: "评估", service: "在线服务"};
const statuses: Record<string, string> = {draft: "草稿", queued: "排队中", running: "运行中", ready: "已就绪", stopped: "已停止", succeeded: "成功",
  failed: "失败", cancelled: "已取消", preparing: "准备中", stopping: "正在停止"};
const partitions: Record<string, string> = {train: "训练集", validation: "验证集", test: "测试集", unassigned: "尚未分区"};
const bases: Record<string, string> = {training: "训练结果（未记录最终验证指标）", validation: "训练时的最终验证",
  evaluation: "评估（数据分区未标记为测试）", test: "独立测试集评估", not_ready: "尚无可用结果"};
const names: Record<string, string> = {accuracy: "准确率", precision: "精确率", recall: "召回率", f1: "F1",
  macro_f1: "Macro F1", loss: "损失", validation_loss: "验证损失", eval_loss: "验证损失",
  validation_samples: "验证样本", samples: "样本", perplexity: "困惑度", response_tokens: "输出 Token"};
const help: Record<string, string> = {
  compatible: "数据版本、任务类型和评估配置一致。差值以第一项为基准。",
  different_protocols_linked: "已核对：独立评估使用这次训练的模型产物。训练验证与独立测试的样本和用途不同，不能当作同一口径排名。",
  different_protocols: "未确认独立评估使用同一训练产物。验证与测试口径不同，不进行排名。",
  independence_unverified: "未能核对这条评估使用了独立测试数据。可以分别查看结果，但不做独立测试比较。",
  INCOMPARABLE_EVALUATIONS: "评估的数据版本、任务类型或配置不同，不能横向比较。",
  EVALUATION_NOT_READY: "只支持已有结果的评估。",
  not_ready: "任务还没有完成，暂时无法比较。",
  INVALID_SOURCE: "结果的数据或模型来源无法核对，不进行比较。",
  unknown_reference: "找不到有效任务，请从本次会话的查询卡片选择。",
  incompatible_kind: "可比较相同口径的评估，也可对照一条训练验证和一条独立测试。",
};
const titles = {datasets: "可用数据版本", dataset_assets: "可用数据集", models: "匹配的模型版本", jobs: "匹配的任务", results: "平台结果", comparison: "结果对比", platform: "平台信息"};
function metric(key: string, n: number) {
  return ["accuracy","precision","recall"].includes(key) ? (100 * n).toFixed(2) + "%" : String(Math.round(n * 10000) / 10000);
}
function delta(key: string, n: number) {
  const sign = n > 0 ? "+" : "";
  if (["accuracy", "precision", "recall"].includes(key)) return sign + (100 * n).toFixed(2) + " 个百分点";
  return sign + String(Math.round(n * 10000) / 10000);
}
function open(path: string) {
  if (/^\/(runs|datasets|models)\/[a-z]+_[a-z0-9]+$/.test(path) || path === "/annotation") navigate(path);
}
</script>

<template>
  <section class="agent-card" :aria-label="props.card.title || titles[props.card.kind]">
    <header><b>{{ props.card.title || titles[props.card.kind] }}</b><span>平台数据</span></header>
    <p v-if="props.card.kind === 'datasets' && props.card.total != null">第 {{ props.card.page }} 页 · 共 {{ props.card.total }} 个可用版本</p>
    <p v-if="props.card.kind === 'dataset_assets' && props.card.total != null">第 {{ props.card.page }} 页 · 共 {{ props.card.total }} 个数据集 · 每项显示最新可用版本</p>
    <p v-if="props.card.match === 'ambiguous'">匹配多个条目，请确认要使用哪一项。</p>
    <p v-if="props.card.match === 'candidate'">未找到精确匹配，下面是候选条目。</p>
    <p v-if="props.card.code && help[props.card.code]">{{ help[props.card.code] }}</p>
    <p v-if="props.card.kind === 'jobs' && props.card.total != null">当前空间 · 本人 · 第 {{ props.card.page }} 页 · 共 {{ props.card.total }} 项</p>
    <p v-if="props.card.kind === 'platform' && props.card.total != null">共 {{ props.card.total }} 项</p>
    <p v-if="!props.card.rows.length && !props.card.code">未找到符合条件的条目。</p>
    <ul v-if="props.card.rows.length">
      <li v-for="row in props.card.rows" :key="row.ref">
        <button v-if="row.path" type="button" @click="open(row.path)" :aria-label="'打开 ' + row.title">{{ row.title }} <span aria-hidden="true">↗</span></button><strong v-else>{{ row.title }}</strong>
        <div class="metadata">
          <template v-if="props.card.kind === 'jobs' && /^R[0-9]+$/.test(row.ref)">{{ row.ref }} · </template>
          <template v-if="row.device">{{ row.device.toUpperCase() }} · </template>
          <template v-if="row.mock">模拟 · </template>
          <template v-if="row.detail">{{ row.detail }}</template>
          <template v-if="row.versions != null">{{ row.versions }} 个版本 · </template>
          <template v-if="row.version != null">v{{ row.version }} · </template>
          <template v-if="row.version_label">{{ row.version_label }} · </template>
          <template v-if="row.task_type && tasks[row.task_type]">{{ tasks[row.task_type] }} · </template>
          <template v-if="row.kind && kinds[row.kind]">{{ kinds[row.kind] }} · </template>
          <template v-if="row.partition">{{ partitions[row.partition] }} · </template>
          <template v-if="row.samples != null">{{ row.samples }} 条</template>
          <template v-if="row.basis">{{ bases[row.basis] }}</template>
          <template v-else-if="row.status">{{ statuses[row.status] || row.status }}</template>
        </div>
        <dl v-if="row.metrics && Object.keys(row.metrics).length">
          <div v-for="(value, key) in row.metrics" :key="key">
            <dt>{{ names[key] || key }}</dt><dd>{{ metric(key, value) }}</dd>
            <small v-if="row.deltas?.[key] != null">{{ delta(key, row.deltas[key]) }}</small>
          </div>
        </dl>
        <p v-if="row.advice">{{ row.advice }}</p>
        <small v-if="row.artifact_ready">已生成可用模型产物</small>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.agent-card { min-width:0; max-width:min(100%, 660px); padding:12px 14px; border:1px solid #dedee4; border-radius:13px; color:#272731; background:#fff; }
.agent-card header { display:flex; justify-content:space-between; gap:10px; align-items:baseline; }
.agent-card header span,.metadata,.agent-card p,.agent-card small { color:#555965; font-size:12px; }
.agent-card p { margin:5px 0; }
.agent-card ul { margin:8px 0 0; padding:0; list-style:none; }
.agent-card li { padding:7px 0; overflow-wrap:anywhere; }
.agent-card li + li { border-top:1px solid #ececf0; }
.agent-card button { text-align:left; color:#222335; font:inherit; font-weight:630; border:0; border-radius:5px; padding:2px;
  background:none; cursor:pointer; }
.agent-card button:hover { text-decoration:underline; }
.agent-card button:focus-visible { outline:2px solid #54658b; }
.agent-card dl { display:flex; flex-wrap:wrap; gap:6px; margin:7px 0 0; }
.agent-card dl div { padding:4px 7px; border-radius:7px; background:#f4f4f7; }
.agent-card dt { color:#565b68; font-size:11px; }
.agent-card dd { margin:0; font-variant-numeric:tabular-nums; font-size:13px; font-weight:600; }
</style>
