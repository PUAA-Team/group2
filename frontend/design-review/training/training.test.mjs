import test from "node:test";
import assert from "node:assert/strict";
import { runs, history, metrics, labels, maxEpoch, summarize, csv, smooth } from "./data.js";
import { curve, heatmap } from "./charts.js";

test("全部轮次使用相同的五类验证集，每类 200 条", () => {
  for (const run of history) {
    assert.equal(run.length, maxEpoch);
    for (const row of run) {
      assert.equal(row.matrix.length, labels.length);
      assert.ok(row.byClass.every(c=>c.support===200));
      assert.equal(row.total, 1000);
      assert.equal(row.matrix.reduce((s,r,i)=>s+r[i],0) / 1000,row.accuracy);
      for (const k of Object.keys(metrics)) assert.ok(Number.isFinite(row[k]));
    }
  }
});
test("实际类别映射到行，预测类别映射到列，零分母有明确结果", ()=>{
  const result = summarize([[3,1,0],[2,4,0],[0,0,0]]);
  assert.equal(result.accuracy,0.7);
  assert.equal(result.byClass[0].precision,0.6);
  assert.equal(result.byClass[0].recall,0.75);
  assert.equal(result.byClass[2].f1,0);
  assert.equal(result.macro,(6/9+8/11)/3);
});
test("优化步随批大小变化，累计时间与回放顺序一致", ()=>{
  history.forEach((run,id)=>run.forEach((p,i)=>{
    assert.equal(p.step,9600*(i+1)/runs[id].batch);
    assert.ok(p.elapsed>(run[i-1]?.elapsed||0));
  }));
});
test("平滑只使用当前和过去的点，原始输入不变", ()=>{
  const raw = [1,3,5];
  assert.deepEqual(smooth(raw,0.5),[1,2,3.5]);
  assert.deepEqual(raw,[1,3,5]);
  assert.deepEqual(smooth([],0),[]);
});
test("CSV 只含勾选的实验和进度条之前的原始值", ()=>{
  const rows = csv([2,0],4).split("\r\n");
  assert.equal(rows.length,9);
  assert.ok(!rows.some(s=>s.includes("R02")));
  assert.equal(rows[1].split(",")[4], history[2][0].loss.toFixed(8));
  assert.ok(rows.at(-1).startsWith("R03,4,600,"));
});
test("对比图保留不同实验的实际数据和缩放范围", ()=>{
  let options;
  const chart={getWidth:()=>380,getOption:()=>({dataZoom:[{start:10,end:90}]}),setOption:v=>options=v};
  const lines=[0,2].map(i=>["accuracy",runs[i].name,runs[i].color,i]);
  curve(chart,lines,{epoch:7,smoothing:0},true,"epoch");
  assert.equal(options.dataZoom[0].start,10);
  assert.equal(options.series.length,2);
  assert.deepEqual(options.series[1].data,history[2].slice(0,7).map(x=>x.accuracy));
});
test("热力图使用原始数量和同一实际类别内的占比", ()=>{
  let options;
  const row=history[0][35];
  heatmap({setOption:v=>options=v},row,true);
  const values=options.series[0].data;
  assert.equal(values.length,25);
  assert.deepEqual(values[1].value,[1,0,row.matrix[0][1]]);
  assert.equal(parseFloat(values[1].label.formatter),row.matrix[0][1]/2);
});
