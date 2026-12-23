import { cssVar, isDarkTheme } from "../../../live/preferences.js";

export const keys={loss:"训练损失",val_loss:"验证损失",accuracy:"训练准确率",val_accuracy:"验证准确率",
  mean_iou:"训练 mIoU",val_mean_iou:"验证 mIoU",foreground_iou:"训练前景 IoU",val_foreground_iou:"验证前景 IoU",
  foreground_dice:"训练前景 Dice",val_foreground_dice:"验证前景 Dice",
  learning_rate:"学习率",samples_per_second:"吞吐量（条/秒）",elapsed_seconds:"已用时间（秒）",
  gradient_norm:"裁剪前梯度范数",val_perplexity:"验证困惑度",val_response_tokens:"验证响应 Token",
  cpu_percent:"CPU %",ram_percent:"内存 %",gpu_percent:"GPU %",vram_percent:"显存 %"};
export function fmt(k,v){
  if(!Number.isFinite(v))return "—";
  if(/accuracy|iou|dice/.test(k))return (100*v).toFixed(2)+"%";
  return String(+v.toPrecision(6));
}
const lightPalette=["#0e806e","#286ac2","#b96a0c","#596978","#a34146","#297b99"];
const palette=()=>lightPalette.map((fallback,index)=>cssVar(`--chart-train-${index+1}`,fallback));
function baseOption(){
  const dark=isDarkTheme();
  return {animation:false,color:palette(),
    textStyle:{fontSize:14,...(dark?{color:cssVar("--chart-text","#a8b5c2")}:{})},
    tooltip:{renderMode:"richText",confine:true,...(dark?{backgroundColor:cssVar("--surface-2","#222b34"),borderColor:cssVar("--line","#3d4a57"),textStyle:{color:cssVar("--ink","#e6edf3")}}:{})},
    aria:{enabled:true}};
}
function legendOption(){
  const dark=isDarkTheme();
  return {type:"scroll",top:0,left:"center",textStyle:{fontSize:14,...(dark?{color:cssVar("--chart-text","#a8b5c2")}:{})},
    ...(dark?{pageTextStyle:{color:cssVar("--chart-text","#a8b5c2")},pageIconColor:cssVar("--chart-text","#a8b5c2"),pageIconInactiveColor:"#667480"}:{}),width:"88%"};
}
function axisTheme(){
  if(!isDarkTheme())return {};
  const line=cssVar("--chart-grid","#2d3a46");
  return {axisLine:{show:true,lineStyle:{color:line}},axisTick:{lineStyle:{color:line}},splitLine:{show:true,lineStyle:{color:line}},axisLabel:{color:cssVar("--chart-text","#a8b5c2")}};
}
const axisLabel={fontSize:14,hideOverlap:true};
export function lineOption(entries,names,axis,weight,compare){
  const series=[];
  for(const {rows,i,job} of entries) for(const k of names){
    let prev;
    const data=[];
    for(const p of rows){
      if(!Number.isFinite(p[axis])||!Number.isFinite(p[k]))continue;
      prev=prev==null?p[k]:weight*prev+(1-weight)*p[k];
      data.push([p[axis],prev,p[k]]);
    }
    if(data.length)series.push({type:"line",name:compare?`${i+1} · ${job.name}`:keys[k],
      encode:{x:0,y:1,tooltip:[2]},data,symbolSize:6,showSymbol:data.length<30,connectNulls:false});
  }
  const base=baseOption(),legend=legendOption(),darkAxis=axisTheme();
  return {...base,legend,tooltip:{...base.tooltip,trigger:"axis",valueFormatter:v=>fmt(names[0],v)},
    grid:{left:8,right:18,top:46,bottom:54,containLabel:true},
    xAxis:{type:"value",min:"dataMin",minInterval:1,...darkAxis,axisLabel:{...axisLabel,...(darkAxis.axisLabel||{})}},
    yAxis:{type:"value",scale:true,...darkAxis,axisLabel:{...axisLabel,...(darkAxis.axisLabel||{}),formatter:v=>fmt(names[0],v)}},
    dataZoom:[{type:"inside",zoomOnMouseWheel:"shift"},{type:"slider",height:18,bottom:7,...(isDarkTheme()?{backgroundColor:cssVar("--surface-2","#222b34"),fillerColor:"rgba(79,195,168,.18)",borderColor:cssVar("--line","#3d4a57"),handleStyle:{color:cssVar("--accent","#4fc3a8"),borderColor:cssVar("--accent","#4fc3a8")},textStyle:{color:cssVar("--chart-text","#a8b5c2"),fontSize:14},dataBackground:{lineStyle:{color:cssVar("--line","#3d4a57")},areaStyle:{color:"rgba(79,195,168,.08)"}}}:{})}],
    series};
}
export function details(result,ratio){
  const {labels,confusion_matrix:m}=result;
  if(!Array.isArray(labels)||!labels.length||!Array.isArray(m)||m.length!==labels.length||
    !m.every(row=>Array.isArray(row)&&row.length===labels.length&&row.every(n=>Number.isSafeInteger(n)&&n>=0)))return null;
  const cells=[];
  const rows=m.map((row,y)=>{
    const count=row.reduce((a,b)=>a+b,0),pred=m.reduce((a,b)=>a+b[y],0),hit=row[y];
    row.forEach((n,x)=>cells.push([x,y,ratio?+(100*n/(count||1)).toFixed(1):n]));
    return {label:labels[y],count,scores:[hit/(pred||1),hit/(count||1),2*hit/((pred+count)||1)]};
  });
  const base=baseOption(),legend=legendOption(),darkAxis=axisTheme(),dark=isDarkTheme();
  const category={type:"category",data:labels,...darkAxis,axisLabel:{...axisLabel,...(darkAxis.axisLabel||{}),width:72,overflow:"truncate"}};
  const grid={left:8,right:18,top:42,bottom:10,containLabel:true};
  const matrix={...base,grid,xAxis:category,yAxis:{...category,inverse:true},
    visualMap:{show:false,min:0,max:ratio?100:Math.max(1,...cells.map(c=>c[2])),dimension:2,inRange:{color:dark?[cssVar("--chart-heat-low","#173c38"),cssVar("--chart-heat-high","#4bc4a7")]:["#edf7f6","#218778"]}},
    series:[{type:"heatmap",data:cells,label:{show:labels.length<=6,fontSize:14,formatter:p=>p.value[2]+(ratio?"%":"")},itemStyle:{borderWidth:2,borderColor:dark?cssVar("--chart-cell-border","#1a2129"):"#fff"}}]};
  const bars={...base,grid,legend,xAxis:{type:"value",max:1,...darkAxis,axisLabel:{...axisLabel,...(darkAxis.axisLabel||{})}},yAxis:{...category,inverse:true},
    series:["精确率","召回率","F1"].map((name,i)=>({name,type:"bar",data:rows.map(r=>r.scores[i])}))};
  return {rows,matrix,bars};
}
export function download(entries){
  const fields=["epoch","step",...Object.keys(keys)];
  const rows=[["job_id",...fields]];
  for(const r of entries)for(const p of r.rows)rows.push([r.job.id,...fields.map(k=>p[k]??"")]);
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob(["\ufeff",rows.map(r=>r.join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"}));
  a.download="training.csv";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}
