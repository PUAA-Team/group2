<script setup>
import { ref, watch, onMounted, onBeforeUnmount } from "vue";
import {init} from "echarts";
const props=defineProps(["title","option","reset"]);
const box=ref();
let chart, observer;
function update(){chart?.setOption(props.option,{replaceMerge:["series"]});}
watch(()=>props.option,update);
watch(()=>props.reset,()=>chart?.dispatchAction({type:"dataZoom",start:0,end:100}));
onMounted(()=>{
  chart=init(box.value);
  update();
  observer=new ResizeObserver(()=>chart.resize());
  observer.observe(box.value);
});
onBeforeUnmount(()=>{observer?.disconnect();chart?.dispose()});
function png(){
  const a=document.createElement("a");
  a.href=chart.getDataURL({pixelRatio:2,backgroundColor:"#fff"});
  a.download=props.title+".png";
  a.click();
}
</script>
<template>
  <section class="tv-panel"><div class="tv-row"><h2>{{ title }}</h2><button class="btn btn-secondary" @click="png">导出 PNG</button></div>
    <!-- Clip only the drawing surface while ResizeObserver updates ECharts.
         The chart's rich-text tooltips are already confined to this surface. -->
    <div ref="box" class="metric-plot-surface" :aria-label="title"></div>
  </section>
</template>

<style scoped>
.metric-plot-surface{height:300px;min-width:0;overflow:hidden}
</style>
