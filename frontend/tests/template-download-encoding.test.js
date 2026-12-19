import test from "node:test";
import assert from "node:assert/strict";
import { templateDownload } from "../live/examples.js";

test("中文 CSV 模板以 UTF-8 BOM 下载，便于 Excel 正确识别", async () => {
  const file = templateDownload("text_classification");
  assert.equal(file.filename, "classification-template.csv");
  assert.equal(file.type, "text/csv;charset=utf-8");
  assert.ok(file.content.startsWith("\uFEFF"));

  const bytes = new Uint8Array(await new Blob([file.content], { type: file.type }).arrayBuffer());
  assert.deepEqual([...bytes.slice(0, 3)], [0xef, 0xbb, 0xbf]);
  const decoded = new TextDecoder("utf-8").decode(bytes);
  assert.ok(decoded.includes("操作简单，上手很快"));
  assert.ok(decoded.includes("响应时间太长"));
});

test("JSONL 模板保持无 BOM，中文内容仍可按行解析", () => {
  const file = templateDownload("llm_sft");
  assert.equal(file.filename, "instruction-template.jsonl");
  assert.ok(!file.content.startsWith("\uFEFF"));
  const rows = file.content.trim().split("\n").map(line => JSON.parse(line));
  assert.equal(rows.length, 2);
  assert.equal(rows[0].input, "操作简单，上手很快");
  assert.equal(rows[0].output, "正向");
});
