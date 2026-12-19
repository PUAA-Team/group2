import { createServer } from "node:http";
import { readFile } from "node:fs/promises";

// 只暴露样例和必要的前端资源。
const files = new Map(["index.html", "app.js", "charts.js", "data.js", "review.css"].map(f => ["/" + f, f]));
const testing = process.argv.includes("--test");
const port = testing ? 8768 : 8767;
if (testing) {
  files.set("/qa.html", "qa.html");
  files.set("/qa.js", "qa.js");
}
files.set("/", "index.html");
files.set("/base.css", "../../styles/base.css");
files.set("/echarts.js", "node_modules/echarts/dist/echarts.min.js");
const mime = { css: "text/css", js: "text/javascript", html: "text/html" };
createServer(async (req, res) => {
  const file = files.get(req.url.split("?")[0]);
  if (!file || !["GET", "HEAD"].includes(req.method) || req.headers.host !== "127.0.0.1:" + port) {
    res.writeHead(404).end();
    return;
  }
  try {
    const bytes = await readFile(new URL(file, import.meta.url));
    res.writeHead(200, {
      "Content-Type": mime[file.split(".").pop()] + "; charset=utf-8",
      "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
      "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'none'; frame-ancestors " + (testing ? "'self'" : "'none'")
    }).end(bytes);
  } catch {
    res.writeHead(404).end();
  }
}).listen(port, "127.0.0.1", () => console.log("http://127.0.0.1:" + port + "/"));
