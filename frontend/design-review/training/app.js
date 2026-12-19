import { runs, metrics, history, maxEpoch, percent, format, csv, labels } from "./data.js";
import { curve, seriesGroups, mount, heatmap, bars } from "./charts.js";

const $ = selector => document.querySelector(selector);
const main = $("main"), dialog = $("#results");
const state = { epoch: 36, focus: 0, selected: new Set([0, 1, 2]), metric: "accuracy", axis: "epoch", smoothing: 0 };
const compare = () => location.hash === "#compare";
const indices = () => compare() ? [...state.selected].sort() : [state.focus];
const current = id => history[id][state.epoch - 1];
const duration = seconds => `${Math.floor(seconds / 60)}分${String(seconds % 60).padStart(2, "0")}秒`;
let timer, charts = [];
const paths = {
  play: "M7 4l13 8-13 8z", pause: "M8 5v14M16 5v14",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5", report: "M5 3h10l4 4v14H5zM9 16v-4m3 4V8m3 8v-6",
  reset: "M4 10a8.2 8.2 0 1 1 1 7M4 4v6h6",
  close: "M6 6l12 12M18 6 6 18", print: "M6 9V3h12v6M6 17H3V9h18v8h-3M6 14h12v7H6z",
  clock: "M12 3a9 9 0 1 0 .01 0M12 7v5l4 2",
  trend: "M3 4v16h18M6 15l5-6 4 3 6-7", chip: "M4 6h16v12H4zM8 10h8v4H8zM9 3v3m6-3v3M9 18v3m6-3v3"
};
const icon = key => `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[key]}"/></svg>`;
const button = (id, label, glyph, primary = false) =>
  `<button id="${id}" class="btn btn-${primary ? "primary" : "secondary"}">${icon(glyph)}${label}</button>`;
const options = (values, selected) => Object.entries(values).map(([k,v]) =>
  `<option value="${k}" ${String(selected) === k ? "selected" : ""}>${v}</option>`).join("");
const clean = root => root.querySelectorAll(".plot").forEach(node => node.dispose?.());
const resultLink = id => `<button class="link" data-detail="${id}">${runs[id].name}</button>`;
function panel(title, key, extra = "") {
  return `<section class="panel">
    <div class="panel-head"><h2>${title}</h2><div class="tools">${extra}
      <button class="icon-button" data-png="${key}" title="导出${title} PNG" aria-label="导出${title} PNG">${icon("download")}</button>
    </div></div>
    <div class="plot" id="chart-${key}" data-key="${key}"></div>
  </section>`;
}

function playback() {
  return `<div class="replay">
    <button class="btn btn-primary" id="play"></button>
    <span id="position"></span>
    <input type="range" aria-label="回放轮次" min="1" max="${maxEpoch}" value="${state.epoch}" id="timeline">
    <select id="rate" aria-label="回放速度" class="select">${options({1:"1×",2:"2×",4:"4×"},1)}</select>
  </div>`;
}
function controls() {
  return `<div class="tools">
    ${compare() ? "" : `<select class="select" aria-label="横轴" id="axis">${options({epoch:"Epoch",step:"Step"},state.axis)}</select>`}
    <label>平滑 <select class="select" id="smooth">${options({"0":"关闭","0.4":"0.4","0.8":"0.8"},state.smoothing)}</select></label>
    ${button("reset","重置缩放","reset")}
  </div>`;
}
function monitor() {
  return `<section class="summary"><div id="numbers"></div>${playback()}</section>
    <div class="row heading"><h2>${icon("trend")}训练曲线</h2>${controls()}</div>
    <div class="panels">
      ${panel("损失 · Loss", "loss")}
      ${panel("准确率 · Accuracy", "accuracy")}
      ${panel("学习率", "lr", '<span id="lr"></span>')}
      ${panel("资源使用率", "resource")}
    </div>`;
}

function comparison() {
  return `<div class="workspace">
    <aside class="panel"><div class="row"><h2>实验列表</h2><span id="count"></span></div>
      <div class="experiments">${runs.map((r,id) => `<div class="experiment" style="--run:${r.color}">
        <div class="row"><label><input aria-label="对比${r.name}" type="checkbox" value="${id}" ${state.selected.has(id) ? "checked" : ""}>${r.id}</label>
          ${resultLink(id)}</div>
        <div class="row"><span>验证准确率</span><b id="acc-${id}"></b></div>
        <div class="row"><span>初始学习率</span><span>${r.lr}</span></div>
      </div>`).join("")}</div>
    </aside>
    <section class="panel overlay"><div class="row heading"><h2>按轮次对比</h2>${controls()}</div>
      ${panel("实验曲线", "overlay", `<select class="select" aria-label="对比指标" id="metric">${options(Object.fromEntries(["accuracy","valLoss","loss","trainAcc","macro","lr","speed"].map(k=>[k,metrics[k]])),state.metric)}</select>`)}
      ${playback()}
    </section></div>
    <section class="panel ranking"><div class="row"><h2>指标与参数</h2><span id="difference"></span></div>
      <div class="scroll"><table><thead><tr>${["实验","Epoch","验证准确率","验证损失","Macro F1","批大小","初始学习率","已用时间"].map(s=>`<th>${s}</th>`).join("")}</tr></thead><tbody></tbody></table></div>
    </section>`;
}
function updateStats() {
  const e = state.epoch, row = current(state.focus);
  $("#position").textContent = `Epoch ${e} / ${maxEpoch}`;
  $("#timeline").value = e;
  $("#timeline").style.setProperty("--progress", percent((e-1)/(maxEpoch-1)));
  $("#play").innerHTML = timer ? icon("pause")+"暂停" : icon("play")+(e===maxEpoch?"重播":"回放");
  if (!compare()) {
    const stats = [["训练进度", percent(e/maxEpoch)],["验证准确率", percent(row.accuracy)],
      ["验证损失", format("valLoss",row.valLoss)],["吞吐量", format("speed",row.speed)],
      ["已用时间",duration(row.elapsed)],["预计剩余",duration(Math.round(row.elapsed/e*(maxEpoch-e)))]];
    $("#numbers").innerHTML = stats.map(([k,v])=>`<div><span>${k}</span><b>${v}</b></div>`).join("");
    $("#lr").textContent = format("lr", row.lr);
    return;
  }
  $("#count").textContent = `已选 ${state.selected.size} / ${runs.length}`;
  document.querySelectorAll(".experiment input").forEach(el => {
    el.disabled = state.selected.size === 1 && el.checked;
    $("#acc-"+el.value).textContent = percent(current(+el.value).accuracy);
  });
  const sorted = indices().sort((a,b)=> current(b).accuracy-current(a).accuracy);
  const gap = current(sorted[0]).accuracy-current(sorted.at(-1)).accuracy;
  $("#difference").textContent = sorted.length > 1 ? `验证准确率相差 ${+(gap*100).toFixed(2)} 个百分点` : "";
  $("tbody").innerHTML = sorted.map((id,i)=>{
    const r = runs[id], p = current(id);
    return `<tr><td><i style="background:${r.color}"></i>${resultLink(id)}</td><td>${e}</td>
      <td class="${i===0?'best':''}">${percent(p.accuracy)}</td><td>${format("valLoss", p.valLoss)}</td>
      <td>${p.macro.toFixed(4)}</td><td>${r.batch}</td><td>${r.lr}</td><td>${duration(p.elapsed)}</td></tr>`;
  }).join("");
}
function update() {
  updateStats();
  for (const {chart, key} of charts) {
    const lines = compare() ? indices().map(i => [state.metric,runs[i].name,runs[i].color,i])
      : seriesGroups[key].map(spec => [...spec,state.focus]);
    curve(chart, lines, state, compare(), compare() ? "epoch" : state.axis);
  }
}
function stop() {
  clearInterval(timer);
  timer = null;
}
function start() {
  stop();
  if (state.epoch === maxEpoch) state.epoch = 1;
  timer = setInterval(() => {
    state.epoch++;
    if (state.epoch === maxEpoch) stop();
    update();
  }, 900 / +$("#rate").value);
  update();
}
function save(href, name) {
  const a = document.createElement("a");
  a.href = href;
  a.download = "模拟-"+name;
  a.click();
}
function results(id) {
  stop();
  updateStats();
  const row = current(id);
  dialog.innerHTML = `<div class="row"><h2 id="result-title">${runs[id].name} · 分类结果</h2>
    <button class="icon-button" id="close" aria-label="关闭">${icon("close")}</button></div>
    <div class="details"><span>模拟数据</span><span>Epoch ${row.epoch}</span><span>验证样本 ${row.total}</span>
    <span>准确率 ${percent(row.accuracy)}</span><span>Macro F1 ${row.macro.toFixed(4)}</span></div>
    <div class="panels"><section><div class="row"><h2>混淆矩阵</h2>
    <select id="ratio" class="select" aria-label="矩阵数值"><option value="count">样本数</option><option value="ratio">行占比</option></select></div>
    <div id="matrix" class="plot"></div><p>行 · 实际类别　　 列 · 预测类别</p></section>
    <section><div class="row"><h2>分类指标</h2></div><div id="bars" class="plot"></div>
    <p id="detail-text"></p></section></div>
    <div class="row footer"><span>新闻语料 v3 · 验证集</span>${button("print","打印报告","print")}</div>`;
  dialog.showModal();
  const chart = mount($("#matrix"));
  const redraw = () => heatmap(chart,row,$("#ratio").value === "ratio");
  redraw();
  bars(mount($("#bars")),row);
  let largest = { n: -1 };
  row.matrix.forEach((values, i) => values.forEach((n,j) => {
    if (i!==j && n > largest.n) largest = {n,i,j};
  }));
  $("#detail-text").textContent = `最多误分　${labels[largest.i]} → ${labels[largest.j]}　${largest.n} 条`;
  $("#ratio").onchange = redraw;
  $("#close").onclick = () => dialog.close();
  $("#print").onclick = () => window.print();
}
dialog.onclose = () => clean(dialog);
function render() {
  stop();
  if (dialog.open) dialog.close();
  clean(main);
  document.querySelectorAll("nav a").forEach(a => a.setAttribute("aria-current", a.hash === (compare() ? "#compare" : "#monitor") ? "page" : "false"));
  const chooser = `<select class="select" id="focus" aria-label="当前实验">${options(runs.map(r=>r.id+" · "+r.name),state.focus)}</select>`;
  main.innerHTML = `<div class="row title"><div class="identity"><h1>${compare()?"实验对比":"新闻主题分类"}</h1>
    <span>${compare()?"新闻主题分类　/　":""}新闻语料 v3</span></div>
    <div class="tools">${compare()?"":chooser}${button("csv","导出 CSV","download")}
    ${compare()?"":button("results-button","结果分析","report",true)}</div></div>
    ${compare()?comparison():monitor()}`;
  charts = [...main.querySelectorAll(".plot")].map(el => ({chart: mount(el),key: el.dataset.key}));
  if (!compare()) window.echarts.connect(charts.slice(0,2).map(c=>c.chart));
  update();
  $("#play").onclick = () => { if (timer) { stop(); updateStats(); } else start(); };
  $("#timeline").oninput = e => { stop(); state.epoch = +e.target.value; update(); };
  $("#rate").onchange = () => { if (timer) start(); };
  $("#reset").onclick = () => charts.forEach(({chart})=>chart.dispatchAction({type:"dataZoom",start:0,end:100}));
  $("#smooth").onchange = e => { state.smoothing = +e.target.value; update(); };
  $("#csv").onclick = () => {
    const url = URL.createObjectURL(new Blob(["\ufeff",csv(indices(),state.epoch)],{type:"text/csv;charset=utf-8"}));
    save(url,"训练指标.csv");
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  };
  if (!compare()) {
    $("#focus").onchange = e => { state.focus = +e.target.value; update(); };
    $("#axis").onchange = e => { state.axis = e.target.value; update(); };
    $("#results-button").onclick = () => results(state.focus);
  } else {
    $("#metric").onchange = e => { state.metric = e.target.value; update(); };
    document.querySelectorAll(".experiment input").forEach(el => el.onchange = () => {
      if (el.checked) state.selected.add(+el.value); else state.selected.delete(+el.value);
      update();
    });
  }
}
main.onclick = e => {
  const btn = e.target.closest("button");
  if (!btn) return;
  if (btn.dataset.detail) results(+btn.dataset.detail);
  if (btn.dataset.png) {
    const {chart,key} = charts.find(c=>c.key===btn.dataset.png);
    save(chart.getDataURL({ pixelRatio:2, backgroundColor:"#fff" }), key+".png");
  }
};
window.addEventListener("hashchange", render);
render();
