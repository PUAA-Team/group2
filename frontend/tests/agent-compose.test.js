import test from "node:test";
import assert from "node:assert/strict";
import { assistantIntent } from "../live/agent-compose.js";

const access = ["datasets.read", "models.read", "training.read", "training.write"];

test("a configured assistant delegates experiment goals, general questions and catalog queries to its model", () => {
  assert.deepEqual(assistantIntent("帮我跑一次完整实验，从训练到独立评估", "model", access), { kind: "adaptive", allowExperiment: true });
  assert.deepEqual(assistantIntent("请用已有模型评估新数据", "model", access), { kind: "adaptive", allowExperiment: true });
  assert.deepEqual(assistantIntent("有哪些可用数据集？", "model", access), { kind: "adaptive", allowExperiment: false });
  assert.deepEqual(assistantIntent("当前有哪些空闲 GPU？", "model", access), { kind: "adaptive", allowExperiment: false });
  assert.deepEqual(assistantIntent("这个结果靠得住吗？", "model", []), { kind: "adaptive", allowExperiment: false });
});

test("missing ACL never enables the experiment action, and missing model cannot start a fixed pipeline", () => {
  assert.deepEqual(assistantIntent("跑一次完整实验", "model", access.slice(0, -1)), { kind: "adaptive", allowExperiment: false });
  assert.deepEqual(assistantIntent("跑一次完整实验", "", access), { kind: "model-required" });
  assert.deepEqual(assistantIntent("请训练分类器", null, access), { kind: "model-required" });
  assert.deepEqual(assistantIntent("有哪些可用数据集？", "", access), { kind: "local" });
});

test("explicit form navigation, grants and blocked actions stay in the local safety surface", () => {
  for (const question of ["打开 Hugging Face 导入", "我有哪些权限？", "请删除训练数据并重新评估", "预览提交"]) {
    assert.equal(assistantIntent(question, "model", access).kind, "local", question);
  }
});
