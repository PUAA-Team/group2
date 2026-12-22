import { test } from "node:test";
import assert from "node:assert/strict";
import { modelRecipient, sameModelDestination } from "../live/agent-model.js";

test("composer displays a model recipient without secrets, path, or query", () => {
  assert.equal(modelRecipient("https://private:token@api.example:8443/path?key=secret"), "api.example:8443");
  for (const invalid of [undefined, "not an endpoint", "http://example.com", "javascript:alert(1)"])
    assert.equal(modelRecipient(invalid), "");
});

test("the pinned destination includes the full endpoint and model, not merely the server name", () => {
  const bound = { endpoint: "https://api.example/v1", model: "one" };
  assert.equal(sameModelDestination(bound, { ...bound, id: "a" }), true);
  assert.equal(sameModelDestination(bound, { ...bound, model: "two" }), false);
  assert.equal(sameModelDestination(bound, { ...bound, endpoint: "https://api.example/v2" }), false);
  assert.equal(sameModelDestination(bound, undefined), false);
});
