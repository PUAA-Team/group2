import test from "node:test";
import assert from "node:assert/strict";
import { metricRows, finalMetrics, comparable, comparisonIds, readEvents } from "../live/training-series.js";
import { lineOption, details } from "../web/src/views/trainingCharts.js";
const item={id:"job_x",kind:"train",task_type:"text_classification",workspace_id:"w",dataset_version_id:"v",config:{seed:1,validation_ratio:0.2},execution:{id:"e",event_seq:2}};
test("训练历史按执行增量读取，重启执行或切换空间不复用旧数据",async()=>{
  const calls=[];
  const api={request:async path=>{calls.push(path);return {data:[{seq:2}]}}};
  const prev={item:{...item,execution:{id:"e",event_seq:1}},events:[{seq:1}]};
  assert.equal((await readEvents(api,"",item,prev)).length,2);
  await readEvents(api,"",{...item,workspace_id:"other"},prev);
  await readEvents(api,"",{...item,execution:{id:"e2",event_seq:2}},prev);
  assert.deepEqual(calls.map(c=>c.at(-1)),["1","0","0"]);
  assert.equal(prev.events.length,1);
});
test("无验证集和语言模型不展示占位准确率",()=>{
  assert.deepEqual(finalMetrics({validation_samples:0,accuracy:0,perplexity:1}),{validation_samples:0});
  const rows=metricRows({item:{task_type:"llm_sft"},events:[{type:"metric",payload:{epoch:1,loss:0,accuracy:0,val_loss:0,validation_samples:0}}]});
  assert.deepEqual(rows,[{epoch:1,loss:0,validation_samples:0}]);
});
test("对比限制任务数量、数据版本、类型与划分",()=>{
  assert.throws(()=>comparisonIds(new URLSearchParams("compare=job_x&compare=job_x")));
  assert.ok(comparable([item,item]));
  for(const patch of [{kind:"service"},{dataset_version_id:"y"},{config:{...item.config,seed:2}},{task_type:"llm_sft"}])assert.ok(!comparable([item,{...item,...patch}]));
});
test("平滑保留原值并使用真实步数，矩阵按行归一化",()=>{
  const chart=lineOption([{rows:[{step:10,loss:1},{step:41,loss:0}],job:item}],["loss"],"step",0.5,false);
  assert.deepEqual(chart.series[0].data[1],[41,0.5,0]);
  const d=details({labels:["a","b"],confusion_matrix:[[3,1],[2,4]]},true);
  assert.equal(d.rows[0].scores[0],0.6);
  assert.equal(d.matrix.series[0].data[1][2],25);
});

test("完成的模拟调度不显示等待提示，其他任务的曲线保持不变", async () => {
  const { mockMetricsNotice } = await import("../live/training-series.js");
  const { renderTrainingDetail } = await import("../live/job-detail.js");
  const mock = {...item, mock:true, status:"succeeded", result:{simulated:true}, config:{epochs:3}};
  const log = {type:"log", payload:{message:"完成"}};
  const point = {type:"metric", payload:{epoch:1, loss:0.25}};
  const rows = events => metricRows({item:mock, events});
  const notice = "模拟训练已完成，不生成真实训练指标";
  assert.equal(mockMetricsNotice(mock, rows([log])), notice);
  assert.equal(mockMetricsNotice({...mock, status:"running"}, []), "");
  assert.equal(mockMetricsNotice({...mock, mock:false}, []), "");
  assert.deepEqual(rows([point]), [{epoch:1, loss:0.25}]);
  assert.equal(mockMetricsNotice(mock, rows([point])), "");

  const render = (job, events) => renderTrainingDetail({
    data: {item:job, events}, params: new URLSearchParams("tab=metrics")
  }, () => "<div>测试曲线</div>");
  assert.match(render(mock, [log]), new RegExp(notice));
  assert.doesNotMatch(render(mock, [log]), /测试曲线/);
  assert.match(render({...mock, mock:false}, [point]), /测试曲线/);
});
