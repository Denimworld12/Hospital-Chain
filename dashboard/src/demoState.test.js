// node --test: what the demo page says when its stream is refused (src/demoState.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { demoConnection } from "./demoState.js";

const DEMO_HUB_ME = { authenticated: false, username: null, account_exists: false, demo_hub: true };
const REAL_HUB_ME = { authenticated: false, username: null, account_exists: true };

test("a demo hub that refuses the stream is full, not a hub without a demo", () => {
  assert.equal(demoConnection(DEMO_HUB_ME, { opened: false }), "busy");
  assert.equal(demoConnection(DEMO_HUB_ME, { opened: true }), "reconnecting");
});

test("only a hub that says it is not a demo hub is reported as having no demo", () => {
  assert.equal(demoConnection(REAL_HUB_ME, { opened: false }), "unavailable");
  assert.equal(demoConnection({ ...REAL_HUB_ME, authenticated: true, username: "admin" }, { opened: false }), "unavailable");
});

test("a hub that could not be asked (a network blip) is retried, not judged", () => {
  assert.equal(demoConnection(null, { opened: false }), "reconnecting");
  assert.equal(demoConnection(undefined, { opened: true }), "reconnecting");
});
