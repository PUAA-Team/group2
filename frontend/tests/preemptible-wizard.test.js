import test from "node:test";
import assert from "node:assert/strict";
import { captureDraft, initialDraft, jobPayload, renderWizard } from "../live/training-wizard.js";

test("训练向导提供可抢占选项并随任务配置提交", () => {
  const ctx = {
    workspace: { id: "ws1" }, params: new URLSearchParams(),
    access: { actions: ["training.write"] },
    session: { user: { id: "u1" }, access: { actions: ["training.write"] } },
    data: {
      options: { models: [{ id: "m1", model_id: "mdl1", name: "模型", version: "v1", task_type: "text_classification" }], datasets: [] },
      projects: [], nodes: [], parameterTemplates: [],
    },
  };
  const draft = initialDraft(ctx);
  draft.step = 2;
  ctx.wizard = draft;
  const html = renderWizard(ctx);
  assert.match(html, /name="preemptible"/);
  assert.ok(html.includes("允许被高优先级任务抢占"));

  const checked = new FormData();
  checked.set("preemptible_present", "1");
  checked.set("preemptible", "on");
  captureDraft(draft, checked);
  assert.equal(draft.values.preemptible, true);
  assert.equal(jobPayload(draft.values).config.preemptible, true);

  const unchecked = new FormData();
  unchecked.set("preemptible_present", "1");
  captureDraft(draft, unchecked);
  assert.equal(draft.values.preemptible, false);
  assert.equal(jobPayload(draft.values).config.preemptible, false);
});
