const frame = document.querySelector("iframe");
const output = document.querySelector("output");
const [route, width, height, mode] = location.search.slice(1).split(",");
frame.width = Number(width);
frame.height = Number(height);

frame.onload = async () => {
  const win = frame.contentWindow;
  const doc = frame.contentDocument;
  const $ = sel => doc.querySelector(sel);
  function check(condition, reason) {
    if (!condition) throw Error(reason);
  }
  function bounds(stage) {
    check(win.innerWidth === +width, "测试宽度 " + win.innerWidth);
    check(doc.documentElement.scrollWidth <= +width, stage+" 页面溢出");
    for (const el of doc.querySelectorAll("button,select,nav a,.plot,input,.experiment,.details")) {
      if (!el.clientWidth || el.closest(".scroll")) continue;
      check(el.getBoundingClientRect().right <= +width + 1, stage+" 控件溢出 "+el.outerHTML.slice(0,80));
      check(parseFloat(win.getComputedStyle(el).fontSize) >= 14, "字号过小");
    }
  }
  function set(selector, value, action="change") {
    const node = $(selector);
    node.value = value;
    node.dispatchEvent(new win.Event(action,{bubbles:true}));
  }
  try {
    const isA = route === "monitor";
    const count = isA ? 4 : 1;
    check(doc.querySelectorAll("main canvas").length === count, "主图数量");
    bounds(route);
    if (mode === "interact") {
      set("#smooth","0.4");
      if (isA) {
        set("#focus","1");
        set("#axis","step");
        check($("#numbers").textContent.includes("88.4%"), "切换实验");
      } else {
        $(".experiment input").click();
        check(doc.querySelectorAll("tbody tr").length === 2, "实验筛选");
        set("#metric","valLoss");
        check(win.echarts.getInstanceByDom($(".plot")).getOption().series.length===2,"曲线数量");
      }
      const chart = win.echarts.getInstanceByDom($(".plot"));
      chart.dispatchAction({type:"dataZoom",start:25,end:80});
      check(chart.getOption().dataZoom[0].start===25,"缩放");
      $("#reset").click();
      check(chart.getOption().dataZoom[0].start===0,"重置缩放");
      set("#timeline", 32, "input");
      set("#rate",4);
      $("#play").click();
      await new Promise(resolve=>setTimeout(resolve,580));
      $("#play").click();
      check(+$("#timeline").value > 32 && $("#play").textContent.includes("回放"),"播放与暂停");
      const downloads = [];
      win.HTMLAnchorElement.prototype.click = function(){ downloads.push([this.download,this.href.slice(0,20)]); };
      $("#csv").click();
      $("[data-png]").click();
      check(downloads[0][1].startsWith("blob:") && downloads[1][1].startsWith("data:image/png"),"导出链接");
      bounds("交互");
    }
    if (mode === "interact" || mode === "results") {
      $(isA?"#results-button":".experiment .link").click();
      check($("dialog").open && doc.querySelectorAll("dialog canvas").length === 2,"分类结果");
      bounds("分类");
      if(mode==="interact") {
        set("#ratio","ratio");
        check(win.echarts.getInstanceByDom($("#matrix")).getOption().series[0].data[0].label.formatter.endsWith("%"),"行占比");
        $("#close").click();
        check(!$("dialog").open,"关闭结果");
      }
    }
    output.dataset.test = "passed";
  } catch (err) {
    output.textContent = err.message;
    output.dataset.test = "failed";
  }
};
frame.src = "/#" + (route === "compare" ? "compare" : "monitor");
