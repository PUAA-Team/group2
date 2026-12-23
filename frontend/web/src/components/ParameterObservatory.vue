<script setup>
import {computed,ref,watch} from "vue";
import MetricPlot from "./MetricPlot.vue";
import {fmt} from "../views/trainingCharts.js";
import {ctx} from "@/stores/app";
import {cssVar,isDarkTheme} from "../../../live/preferences.js";

const props=defineProps({snapshots:{type:Array,required:true},active:Boolean});
const type=ref("weight"), layer=ref("");
const options=computed(()=>[...new Set(props.snapshots.flatMap(entry=>entry.tensors
  .filter(t=>t.kind===type.value).map(t=>t.name)))]);
watch(options,names=>{if(!names.includes(layer.value))layer.value=names[0]||""},{immediate:true});
const rows=computed(()=>props.snapshots.flatMap(entry=>entry.tensors
  .filter(t=>t.kind===type.value && t.name===layer.value).map(t=>({...t,step:entry.step,epoch:entry.epoch}))));
const newest=computed(()=>rows.value.at(-1));
const precisions=value=>fmt("",value);
const darkTheme=()=>{void ctx.themeResolved;return isDarkTheme();};
const palette=()=>[cssVar("--chart-train-1","#0e806e"),cssVar("--chart-train-2","#286ac2"),cssVar("--chart-train-3","#b96a0c")];
function design(){
  const dark=darkTheme();
  return {animation:false,color:palette(),
    tooltip:{confine:true,renderMode:"richText",trigger:"axis",...(dark?{backgroundColor:cssVar("--surface-2","#222b34"),borderColor:cssVar("--line","#3d4a57"),textStyle:{color:cssVar("--ink","#e6edf3")}}:{})},
    grid:{left:56,right:18,top:40,bottom:44},aria:{enabled:true}};
}
function axisTheme(){
  if(!darkTheme())return {};
  const grid=cssVar("--chart-grid","#2d3a46"),text=cssVar("--chart-text","#a8b5c2");
  return {axisLine:{lineStyle:{color:grid}},axisTick:{lineStyle:{color:grid}},splitLine:{lineStyle:{color:grid}},axisLabel:{color:text}};
}
const bins=computed(()=>{
  const base=design(),axis=axisTheme();
  return {...base,
  tooltip:{...base.tooltip,formatter:params=>{
    const i=params[0].dataIndex, edge=newest.value.edges[i];
    const floor=i?newest.value.edges[i-1]:newest.value.min;
    return `${i?"(":"["}${precisions(floor)}, ${precisions(edge)}]：${newest.value.counts[i]} 个采样值`;
  }},
  xAxis:{type:"category",name:"桶上界",nameLocation:"middle",nameGap:27,
    data:newest.value.edges.map(precisions),...axis,axisLabel:{hideOverlap:true,...(axis.axisLabel||{})}},
  yAxis:{type:"value",minInterval:1,name:"个数",...axis},
  series:[{type:"bar",name:"采样数",data:newest.value.counts}]
  };
});
const percentiles=computed(()=>{
  const axis=axisTheme();
  return {...design(),legend:{data:["P05","P50","P95"],left:"center",top:0,...(darkTheme()?{textStyle:{color:cssVar("--chart-text","#a8b5c2")}}:{})},
  xAxis:{type:"value",name:"Optimizer step",nameLocation:"middle",nameGap:27,min:"dataMin",...axis},
  yAxis:{type:"value",scale:true,...axis,axisLabel:{formatter:precisions,...(axis.axisLabel||{})}},
  series:["P05","P50","P95"].map(key=>({type:"line",name:key,showSymbol:rows.value.length<25,
    data:rows.value.map(row=>[row.step,row[key.toLowerCase()]])}))};
});
</script>

<template>
  <section id="parameter-observatory" class="observation" aria-label="参数观测">
    <header class="observation-title">
      <div>
        <span class="observation-kicker">TENSORBOARD · 参数观测</span>
        <h2>权重与梯度分布</h2>
        <p>仅展示选定层的采样统计；梯度取每轮最后一次更新前，权重取更新后。</p>
      </div>
      <div v-if="snapshots.length" class="observation-select">
        <label>信号 <select class="select" v-model="type" aria-label="分布信号"><option value="weight">权重</option><option value="gradient">梯度</option></select></label>
        <label v-if="options.length">参数 <select class="select" v-model="layer" aria-label="参数层"><option v-for="name in options" :key="name">{{name}}</option></select></label>
      </div>
    </header>
    <template v-if="newest">
      <div class="observation-stats">
        <span>位置 <strong>Epoch {{newest.epoch}} · Step {{newest.step}}</strong></span>
        <span>有限样本 <strong>{{newest.samples}} / {{newest.elements}}</strong></span>
        <span>范围 <strong>{{precisions(newest.min)}} 至 {{precisions(newest.max)}}</strong></span>
        <span>P50 <strong>{{precisions(newest.p50)}}</strong></span>
      </div>
      <div class="observation-plots">
        <MetricPlot :title="'当前分布 · Epoch '+newest.epoch" :option="bins"/>
        <MetricPlot title="分位数随训练变化" :option="percentiles"/>
      </div>
    </template>
    <div v-else class="empty-state">{{active?'等待参数分布采样':'本任务未采集该类参数分布。已有标量和结果不受影响。'}}</div>
  </section>
</template>

<style scoped>
.observation{display:grid;gap:16px;border:1px solid var(--line);border-radius:12px;padding:20px;background:#f5f9ff}
.observation-title{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap}
.observation-title h2{margin:5px 0}.observation-title p{margin:0;color:#475b70}
.observation-kicker{font-size:11px;font-weight:800;letter-spacing:.1em;color:#215a92}
.observation-select{display:flex;gap:10px;align-items:center;flex-wrap:wrap;min-width:0}
.observation-select label{display:flex;gap:6px;align-items:center;min-width:0}
.observation-select .select{max-width:min(325px,70vw);width:auto}
.observation-stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.observation-stats span{padding:10px;border-radius:8px;background:white;color:#475b70}
.observation-stats strong{display:block;margin-top:4px;color:#16304d;overflow-wrap:anywhere}
.observation-plots{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
@media(max-width:950px){.observation-stats{grid-template-columns:repeat(2,minmax(0,1fr))}.observation-plots{grid-template-columns:1fr}}
</style>
