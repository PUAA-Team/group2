import { history, smooth, format, labels, percent } from "./data.js";

const font = { fontFamily: '"Microsoft YaHei UI", sans-serif', fontSize: 14, color: "#505c6a" };
const tooltip = { confine: true, transitionDuration: 0, textStyle: font, padding: [9, 13] };
const gridLine = { lineStyle: { color: "#e6ebf0", type: "dashed" } };
const blue = "#3375cf", teal = "#148876", ochre = "#b56b16";
export const seriesGroups = {
  loss: [["loss", "训练集", teal], ["valLoss", "验证集", blue]],
  accuracy: [["trainAcc", "训练集", teal], ["accuracy", "验证集", blue]],
  lr: [["lr", "学习率", teal]],
  resource: [["gpu", "GPU", teal], ["vram", "显存", blue], ["cpu", "CPU", ochre], ["ram", "内存", "#657287"]]
};

export function mount(node) {
  const chart = window.echarts.init(node);
  const observer = new ResizeObserver(() => { if (node.clientWidth) chart.resize(); });
  observer.observe(node);
  node.dispose = () => { observer.disconnect(); chart.dispose(); };
  return chart;
}

export function curve(chart, lines, state, compare, axis) {
  const points = history[0].slice(0, state.epoch);
  const key = lines[0][0], small = chart.getWidth() < 460;
  const fraction = ["accuracy", "trainAcc", "gpu"].includes(key);
  const multi = lines.length > 1;
  const step = axis === "step";
  const raw = lines.map(([field,,, id]) => history[id].slice(0, state.epoch).map(p => p[field]));
  const decimals = key === "lr" ? 4 : key === "speed" ? 0 : 2;
  const xLabels = points.map((p, i) => String(step ? history[lines[0][3]][i].step : p.epoch));
  const activeZoom = chart.getOption()?.dataZoom?.[0];
  const compact = key === "gpu" && small;
  const zoom = { start: activeZoom?.start ?? 0, end: activeZoom?.end ?? 100 };
  chart.setOption({
    animation: false, textStyle: font,
    aria: { enabled: true },
    grid: { left: key === "lr" ? 70 : 54, right: 20, top: compact ? 68 : 43, bottom: compare ? 67 : 35,
      outerBoundsMode: "none" },
    legend: { show: multi || compare, top: 0, left: "center", itemWidth: 19, itemHeight: 9, textStyle: font,
      itemGap: compact ? 11 : 22, icon: "roundRect" },
    tooltip: { ...tooltip, trigger: "axis", axisPointer: { type: "line", lineStyle: { color: "#687a8b" } },
      formatter(params) {
        const i = params[0].dataIndex;
        return `<b>${step ? "Step" : "Epoch"} ${xLabels[i]}</b>` + params.map(p =>
          `<div>${p.marker} ${p.seriesName}　<b>${format(lines[p.seriesIndex][0], raw[p.seriesIndex][i])}</b></div>`).join("");
      }
    },
    dataZoom: [
      { type: "inside", xAxisIndex: 0, zoomOnMouseWheel: "shift", moveOnMouseMove: true, ...zoom },
      ...(compare ? [{ type: "slider", height: 20, bottom: 4, borderColor: "#dbe4e7", showDetail: false,
        fillerColor: "#237d721c", brushSelect: true, ...zoom }] : [])
    ],
    xAxis: { type: "category", boundaryGap: false, data: xLabels, axisLine: { lineStyle: { color: "#ced7df" } },
      axisTick: { show: false }, axisLabel: { ...font, margin: 12, hideOverlap: true, showMaxLabel: true,
        interval: Math.max(0, Math.ceil(points.length / (small ? 5 : 10)) - 1) } },
    yAxis: { type: "value", min: fraction && key !== "gpu" ? "dataMin" : 0, max: fraction ? 1 : null,
      splitNumber: 4, splitLine: gridLine,
      axisLabel: { ...font, hideOverlap: true, formatter: v => fraction ? Math.round(v*100) + "%" : +v.toFixed(decimals) + "" } },
    series: lines.map(([field, name, color], i) => {
      const data = smooth(raw[i], ["lr","gpu","vram","cpu","ram"].includes(field) ? 0 : state.smoothing);
      return { name, type: "line", symbol: "circle", symbolSize: 6, showSymbol: data.length === 1,
        data, lineStyle: { color, width: 2.3 }, itemStyle: { color }, emphasis: { focus: "series" },
        areaStyle: compare || key === "gpu" ? undefined : {
          color: new window.echarts.graphic.LinearGradient(0, 0, 0, 1,
            [{ offset: 0, color: color + "2b" }, { offset: 1, color: color + "02" }])
        },
        markPoint: { symbol: "circle", symbolSize: 7, label: { show: false },
          data: [{ coord: [data.length - 1, data.at(-1)] }] }
      };
    })
  }, { replaceMerge: ["series"] });
}

export function heatmap(chart, row, ratio) {
  const data = row.matrix.flatMap((values, i) => values.map((value, j) => {
    const amount = value / row.byClass[i].support;
    return { value: [j, i, value], label: { color: amount > 0.47 ? "#fff" : "#25464a",
      formatter: ratio ? percent(amount).replace(".0%", "%") : String(value) } };
  }));
  const axis = { type: "category", data: labels, axisLine: { show: false }, axisTick: { show: false },
    axisLabel: { ...font, interval: 0 } };
  chart.setOption({ animation: false, aria: { enabled: true }, grid: { left: 44, top: 35, bottom: 5, right: 4 },
    visualMap: { show: false, min: 0, max: row.byClass[0].support, dimension: 2,
      inRange: { color: ["#edf6f4", "#9bd4c8", "#3d9584", "#125e55"] } },
    xAxis: { ...axis, position: "top" }, yAxis: { ...axis, inverse: true },
    tooltip: { ...tooltip, formatter: ({ value: [x,y,v] }) => `实际 ${labels[y]} → 预测 ${labels[x]}<br>${v} 条 · ${percent(v/row.byClass[y].support)}` },
    series: [{ type: "heatmap", data, label: { show: true, fontSize: 14 }, itemStyle: { borderColor: "#fff", borderWidth: 3 },
      emphasis: { itemStyle: { borderColor: teal, borderWidth: 2 } } }]
  });
}

export function bars(chart, row) {
  const details = [["precision", "精确率", blue], ["recall", "召回率", ochre], ["f1", "F1", teal]];
  chart.setOption({ animation: false, aria: { enabled: true }, textStyle: font, grid: { top: 42, left: 44, right: 26, bottom: 35 },
    tooltip: { ...tooltip, trigger: "axis", valueFormatter: percent },
    legend: { textStyle: font, itemWidth: 16, itemHeight: 10, itemGap: 12, top: 0 },
    xAxis: { type: "value", max: 1, splitNumber: 4, splitLine: gridLine, axisLabel: { ...font, formatter: n => Math.round(n*100)+"%" } },
    yAxis: { type: "category", data: labels, inverse: true, axisLine: { show: false }, axisTick: { show: false }, axisLabel: font },
    series: details.map(([key, name, color]) => ({ name, type: "bar", barWidth: 8, itemStyle: { color, borderRadius: [0, 2, 2, 0] },
      data: row.byClass.map(c => c[key]) }))
  });
}
