// Stage 23-3 资产/项目物理删除与工作空间清空后删除：
// 资产/项目删除弹窗二次确认（不可恢复提示 + 必选确认勾选框，附版本数/任务数），
// 未勾选时保存流程拒绝调用删除接口；工作空间删除弹窗明确磁盘文件一并清除。
import test from "node:test";
import assert from "node:assert/strict";
import { governanceDialog, saveGovernance } from "../live/governance.js";
import { projectDialog, saveProject } from "../live/projects.js";
import { administrationDialog } from "../live/administration.js";

const ctx = { workspace: { id: "w1", name: "研发组" } };

function formWithConfirm() {
  const form = new FormData();
  form.append("confirm_delete", "on");
  return form;
}

test("资产删除弹窗：显示版本数与不可恢复提示，须勾选确认才可删除", async () => {
  const modal = { kind: "gov-delete", item: { id: "d1", name: "待删数据", workspace_id: "w1", assetKind: "datasets", versionCount: 3 } };
  const dialog = governanceDialog(modal);
  assert.equal(dialog.title, "彻底删除资产");
  assert.ok(dialog.fields.includes("3 个版本"), "应显示待删版本数");
  assert.ok(dialog.fields.includes("不可恢复"), "应明确提示不可恢复");
  assert.ok(dialog.fields.includes('name="confirm_delete"'), "应有确认勾选框");
  assert.ok(dialog.fields.includes("required"), "确认勾选框应为必填");

  // 未勾选时拒绝调用删除接口
  await assert.rejects(() => saveGovernance({}, modal, new FormData()), /请先勾选确认删除不可恢复/);
  let request = null;
  const api = { async request(path, options) { request = { path, ...options }; } };
  const result = await saveGovernance(api, modal, formWithConfirm());
  assert.equal(request.path, "/workspaces/w1/datasets/d1");
  assert.equal(request.method, "DELETE");
  assert.deepEqual(result, { destination: "/datasets" });

  // 版本数缺失时回落为“全部版本”，不泄露 undefined
  const fallback = governanceDialog({ kind: "gov-delete", item: { id: "d2", name: "旧数据", workspace_id: "w1", assetKind: "models" } });
  assert.ok(fallback.fields.includes("全部版本") && !fallback.fields.includes("undefined"), "版本数缺失应回落显示");
});

test("项目删除弹窗：显示任务数提示，须勾选确认才可删除", async () => {
  const modal = { kind: "project-delete", item: { id: "p1", name: "待删项目", job_count: 2 }, workspaceId: "w1" };
  const dialog = projectDialog(modal);
  assert.equal(dialog.title, "彻底删除项目");
  assert.ok(dialog.fields.includes("不可恢复"), "应明确提示不可恢复");
  assert.ok(dialog.fields.includes("2 个任务记录"), "有关联任务时应提示删除将被拒绝");
  assert.ok(dialog.fields.includes('name="confirm_delete"'), "应有确认勾选框");

  await assert.rejects(() => saveProject({}, modal, new FormData()), /请先勾选确认删除不可恢复/);
  let request = null;
  const api = { async request(path, options) { request = { path, ...options }; } };
  const result = await saveProject(api, modal, formWithConfirm());
  assert.equal(request.path, "/workspaces/w1/projects/p1");
  assert.equal(request.method, "DELETE");
  assert.deepEqual(result, { destination: "/projects" });

  const clean = projectDialog({ kind: "project-delete", item: { id: "p2", name: "干净项目", job_count: 0 } });
  assert.ok(!clean.fields.includes("任务记录"), "无任务时不应提示任务数");
});

test("工作空间删除弹窗：明确空间目录存储文件一并从磁盘清除", () => {
  const dialog = administrationDialog({ kind: "workspace-delete" }, ctx);
  assert.equal(dialog.title, "删除工作空间");
  assert.ok(dialog.fields.includes("需已清空"), "仍应提示先清空空间");
  assert.ok(dialog.fields.includes("从磁盘清除"), "应明确磁盘文件一并清除");
  assert.ok(dialog.fields.includes("不可恢复"), "应明确提示不可恢复");
  assert.ok(dialog.fields.includes('name="confirm_name"'), "仍须输入空间名称确认");
});
