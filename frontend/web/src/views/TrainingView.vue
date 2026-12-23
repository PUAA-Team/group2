<script setup>
import {computed,ref,onBeforeUnmount,watch} from "vue";
import {ctx} from "@/stores/app";
import MetricPlot from "../components/MetricPlot.vue";
import ParameterObservatory from "../components/ParameterObservatory.vue";
import {metricRows,finalMetrics,mockMetricsNotice} from "@live/training-series.js";
import {lineOption,details,keys,fmt,download} from "./trainingCharts.js";

const compare=!!ctx.data.comparison;
const analysis=ctx.params.get("tab")==="analysis"&&!compare;
const all=computed(()=>(ctx.data.comparison||[ctx.data]).map((entry,i)=>({
  job:entry.item, rows:metricRows(entry), result:finalMetrics(entry.item.result),i
})));
const selected=ref(all.value.map(r=>r.i));
const active=computed(()=>all.value.filter(r=>selected.value.includes(r.i)));
const first=computed(()=>active.value[0]);
const mockNotice=computed(()=>compare?"":mockMetricsNotice(first.value.job,first.value.rows));
const max=computed(()=>Math.max(0,...active.value.flatMap(r=>r.rows.map(p=>p.epoch))));
const position=ref(null),speed=ref(1),playing=ref(false),axis=ref("epoch"),weight=ref(0),reset=ref(0),field=ref("val_accuracy"),ratio=ref(false);
const epoch=computed(()=>Math.min(position.value??max.value,max.value));
const visible=computed(()=>active.value.map(r=>({...r,rows:r.rows.filter(p=>p.epoch<=epoch.value)})));
const last=computed(()=>visible.value[0].rows.at(-1)||{});
const fields=computed(()=>Object.keys(keys).filter(k=>active.value.every(r=>r.rows.some(p=>Number.isFinite(p[k])))));
watch(fields,f=>{if(!f.includes(field.value))field.value=f[0]}, {immediate:true});
const groups=computed(()=>compare ? (field.value?[[keys[field.value],field.value]]:[]) :
  [["损失","loss","val_loss"],["准确率","accuracy","val_accuracy"],["mIoU","mean_iou","val_mean_iou"],
   ["前景 IoU / Dice","val_foreground_iou","val_foreground_dice"],["学习率","learning_rate"],
   ["资源使用率","cpu_percent","ram_percent","gpu_percent","vram_percent"],["吞吐量","samples_per_second"],
   ["梯度范数","gradient_norm"],["验证困惑度","val_perplexity"],["验证 Token","val_response_tokens"]]
   .filter(g=>g.slice(1).some(k=>fields.value.includes(k))));
const distributions=computed(()=>compare?[]:(ctx.data.events||[])
  .filter(event=>event.type==="distribution" && event.payload?.epoch<=epoch.value)
  .map(event=>event.payload));
const stats=computed(()=>details(first.value.result,ratio.value));
let timer;
function stop(){clearInterval(timer);playing.value=false}
function play(){
  if(playing.value){stop();return}
  position.value=epoch.value>=max.value?1:epoch.value;
  playing.value=true;
  timer=setInterval(()=>{
    position.value++;
    if(position.value>=max.value){stop();position.value=null}
  },900/speed.value);
}
watch(speed,()=>{if(playing.value){stop();play()}});
watch(selected,()=>{stop();position.value=null});
onBeforeUnmount(stop);
const eta=computed(()=>{
  const p=last.value;
  if(!p.elapsed_seconds||!p.epoch||!first.value.job.config.epochs)return "—";
  return Math.max(0,Math.round(p.elapsed_seconds*(first.value.job.config.epochs/p.epoch-1)))+" 秒";
});
function printReport(){window.print()}
function scrollParameters(){document.getElementById("parameter-observatory")?.scrollIntoView({behavior:"smooth"})}
</script>
<template>
<div class="training-view" :data-theme="ctx.themeResolved">
  <div class="tv-row">
    <strong>{{first.job.dataset_name}} · v{{first.job.dataset_number}}</strong>
    <template v-if="!analysis && !mockNotice">
      <select class="select" v-if="compare && fields.length" v-model="field" aria-label="对比指标"><option v-for="k in fields" :value="k">{{keys[k]}}</option></select>
      <select class="select" v-model="axis" aria-label="横轴"><option value="epoch">Epoch</option><option value="step">Step</option></select>
      <label>平滑 <select class="select" v-model.number="weight"><option value="0">关闭</option><option>0.4</option><option>0.8</option></select></label>
      <button class="btn btn-secondary" @click="reset++">重置缩放</button>
      <button class="btn btn-secondary" :disabled="!max" @click="download(visible)">导出 CSV</button>
      <a v-if="!compare && !first.job.mock" class="btn btn-primary"
        :href="'/api/v1/workspaces/'+ctx.workspace.id+'/jobs/'+first.job.id+'/tensorboard/view/'"
        target="_blank" rel="noopener noreferrer">打开 TensorBoard ↗</a>
      <a v-if="!compare && max" class="btn btn-secondary" :href="'/api/v1/workspaces/'+ctx.workspace.id+'/jobs/'+first.job.id+'/tensorboard'" download>导出事件文件</a>
    </template>
    <button v-else-if="analysis && !mockNotice" class="btn btn-primary" @click="printReport">打印报告</button>
  </div>
  <div v-if="mockNotice" class="empty-state">{{mockNotice}}</div>
  <template v-else-if="analysis">
    <div v-if="first.job.status!=='succeeded'" class="empty-state">训练完成后显示最终结果</div>
    <template v-else>
      <div class="tv-panel tv-row">
        <span v-for="[key,name] in [['training_samples','训练样本'],['validation_samples','验证样本'],['validation_loss','验证损失'],['accuracy','准确率'],['mean_iou','验证 mIoU'],['foreground_iou','前景 IoU'],['foreground_dice','前景 Dice'],['macro_f1','Macro F1'],['response_tokens','响应 Token'],['perplexity','困惑度']]" :key="key">
          <template v-if="first.result[key]!=null">{{name}}　<b>{{fmt(key,first.result[key])}}</b></template>
        </span>
      </div>
      <p v-if="first.result.validation_samples===0">没有验证样本</p>
      <template v-if="stats">
        <div class="tv-row">行代表实际类别，列代表预测类别<label><input type="checkbox" v-model="ratio"> 显示行占比</label></div>
        <div class="tv-grid"><MetricPlot title="混淆矩阵" :option="stats.matrix"/><MetricPlot title="分类指标" :option="stats.bars"/></div>
        <div class="tv-scroll"><table><thead><tr><th>类别</th><th>样本数</th><th>精确率</th><th>召回率</th><th>F1</th></tr></thead>
        <tbody><tr v-for="r in stats.rows"><td>{{r.label}}</td><td>{{r.count}}</td><td v-for="v in r.scores">{{v.toFixed(4)}}</td></tr></tbody></table></div>
      </template>
    </template>
  </template>
  <template v-else>
    <div v-if="!compare" class="tv-panel tv-row">
      <span>进度　<b>{{epoch}} / {{first.job.config.epochs}}</b></span>
      <span v-for="k in ['val_accuracy','val_loss','samples_per_second','elapsed_seconds'].filter(k=>fields.includes(k))">{{keys[k]}}　<b>{{fmt(k,last[k])}}</b></span>
      <span v-if="first.job.status==='running' && position===null">预计剩余　<b>{{eta}}</b></span>
      <a class="row-link" :href="'#/runs/'+first.job.id+'?tab=analysis'">结果分析</a>
      <a class="row-link" href="#parameter-observatory" @click.prevent="scrollParameters">权重与梯度 ↓</a>
    </div>
    <div v-if="max" class="tv-row tv-panel">
      <button class="btn btn-primary" @click="play" :disabled="max<2">{{playing?'暂停':'回放'}}</button>
      Epoch {{epoch}} / {{max}}
      <input type="range" min="1" :max="max" :value="epoch" aria-label="回放轮次" @input="stop();position=Number($event.target.value)">
      <select class="select" aria-label="回放倍速" v-model.number="speed"><option v-for="n in [1,2,4]" :value="n">{{n}}×</option></select>
      <button class="btn btn-secondary" @click="stop();position=null">最新</button>
    </div>
    <div :class="compare?'tv-compare':'tv-grid'">
      <aside class="tv-panel" v-if="compare"><h2>实验列表</h2>
        <div v-for="r in all" :key="r.job.id">
          <input type="checkbox" :value="r.i" v-model="selected" :aria-label="r.job.name" :disabled="selected.length===1 && selected.includes(r.i)">
          <a class="row-link" :href="'#/runs/'+r.job.id+'?tab=analysis'">{{r.i+1}} · {{r.job.name}}</a>
        </div>
      </aside>
      <MetricPlot v-for="[title,...names] in groups" :key="title" :title="title" :reset="reset"
        :option="lineOption(visible,names,axis,weight,compare)"/>
      <div v-if="!groups.length" class="empty-state">{{compare?'所选实验暂无共同指标':'等待训练指标'}}</div>
    </div>
    <ParameterObservatory v-if="!compare" :snapshots="distributions" :active="first.job.status==='running'" />
    <div class="tv-scroll" v-if="compare">
      <table><thead><tr><th>实验</th><th>Epoch</th><th>验证损失</th><th>验证准确率</th><th>最终 Macro F1</th><th>批大小</th><th>学习率</th></tr></thead>
      <tbody><tr v-for="r in visible"><td>{{r.job.name}}</td><td>{{r.rows.at(-1)?.epoch??'—'}}</td>
      <td v-for="k in ['val_loss','val_accuracy']">{{fmt(k,r.rows.at(-1)?.[k])}}</td><td>{{fmt('macro_f1',r.result.macro_f1)}}</td><td>{{r.job.config.batch_size}}</td><td>{{r.job.config.learning_rate}}</td></tr></tbody></table>
    </div>
    <details v-else-if="max"><summary>原始指标</summary><div class="tv-scroll"><table><thead><tr><th>Epoch</th><th>Step</th><th v-for="k in fields">{{keys[k]}}</th></tr></thead>
      <tbody><tr v-for="p in visible[0].rows"><td>{{p.epoch}}</td><td>{{p.step}}</td><td v-for="k in fields">{{fmt(k,p[k])}}</td></tr></tbody></table></div></details>
  </template>
</div>
</template>
<style>
.training-view{display:grid;grid-template-columns:minmax(0,1fr);gap:16px;margin-top:18px;font-variant-numeric:tabular-nums}
.tv-row{display:flex;align-items:center;gap:12px;flex-wrap:wrap;justify-content:space-between}
.tv-row strong{margin-right:auto}.tv-row .select{width:auto}.tv-row input[type=range]{flex:1;accent-color:var(--blue);min-width:90px}
.tv-panel,.tv-scroll{background:white;border:1px solid var(--line);padding:16px;border-radius:8px;min-width:0}
.tv-panel h2{margin:0}.tv-panel .tv-row{margin-bottom:12px}
.tv-grid,.tv-compare{display:grid;gap:16px;grid-template-columns:repeat(2,minmax(0,1fr))}
.tv-compare{grid-template-columns:230px minmax(0,1fr)}
.tv-compare aside div{padding:16px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
.tv-scroll{overflow:auto;padding:0}.tv-scroll table{width:100%;border-collapse:collapse;white-space:nowrap}
.tv-scroll :is(th,td){padding:12px;text-align:left;border-bottom:1px solid var(--line)}.tv-scroll th{background:#f7f9fb}
.training-view summary{cursor:pointer;padding:10px 0}
@media(max-width:1100px){.tv-grid,.tv-compare{grid-template-columns:minmax(0,1fr)}}
@media print{body:has(.training-view) :is(.sidebar,.topbar,.tabs,.btn,.console-crumb){display:none!important}body:has(.training-view) .main-area{margin:0;padding:0}.tv-scroll{overflow:visible}}
</style>
