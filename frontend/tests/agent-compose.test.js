import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { assistantAvailability } from "../live/agent-compose.js";

const access = ["datasets.read", "models.read", "training.read", "training.write"];

test("the common chat entry uses the selected provider and capability hints, never a question classifier", () => {
  assert.deepEqual(assistantAvailability("model", access), { providerReady: true, mayProposeExperiment: true });
  assert.deepEqual(assistantAvailability("model", access.slice(0, -1)), { providerReady: true, mayProposeExperiment: false });
  assert.equal(assistantAvailability("", access).providerReady, false);
  const view = readFileSync(new URL("../web/src/components/TrainingAgent.vue", import.meta.url), "utf8");
  const submit = view.slice(view.indexOf("async function submitPrompt"), view.indexOf("const manualTool"));
  assert.match(submit, /assistantAvailability\(connection\?\.id, ctx\.access\.actions\)/);
  assert.match(submit, /"\/adaptive-agents"/);
  assert.doesNotMatch(submit, /assistantIntent|planQuestion|send\(question\)/);
});
