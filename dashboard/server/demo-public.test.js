// node --test: what the public demo hub serves a stranger.
// - The model card at the end of the loop. The shipped recording predates the card saying whether every hospital
//   finished (no all_done, no max_residual), so the demo hub fills those from the recording's own frames
//   (server/replay.js completeModelCard): a finished, agreed run must say so on the card too.
// - Its page is marked as a demo hub's (data-hub="demo"), so the UI offers no sign-in there without asking the hub.

import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { DemoLoop } from "./demo.js";
import { markDemoPage, startDemoHub } from "./demo-hub.js";
import { completeModelCard } from "./replay.js";

const SHIPPED = JSON.parse(fs.readFileSync(new URL("./demo-recording.json", import.meta.url), "utf8"));

const snapshot = ({ runState = "completed", converged = 9, rounds = [10, 10], model = {} } = {}) => ({
  nodes: rounds.map((r, i) => ({ node_id: `h${i}`, run_state: runState, current_round: r })),
  topology: { chain: rounds.map((_, i) => `h${i}`) },
  consensus: { series: [{ round: 9, "h0|h1": 0.5 }, { round: 10, "h0|h1": 0.0004 }] },
  model: { available: true, run_state: runState, round: 10, converged_round: converged, weights: null, ...model },
});

test("the shipped recording, played to its end, shows a card that says the hospitals agreed", () => {
  const loop = new DemoLoop(SHIPPED, { holdS: 12 });
  const end = loop.snapshotAt(loop.duration * 1000);
  assert.equal(end.demo.ended, true);
  assert.equal(end.model.run_state, "completed");
  assert.equal(end.model.converged_round, 127);
  assert.equal(end.model.all_done, true);
  assert.ok(Math.abs(end.model.max_residual - 3.67e-4) < 1e-6, `max_residual ${end.model.max_residual}`);
  // still no weights: the demo shows no model
  assert.notEqual(end.model.final, true);
  assert.equal(end.model.weights, null);
});

test("mid-run, the shipped recording's card is not done, and its residual is the gap at the card's round", () => {
  const loop = new DemoLoop(SHIPPED, { holdS: 12 });
  const mid = loop.snapshotAt(20000).model;
  assert.equal(mid.run_state, "running");
  assert.equal(mid.all_done, false);
  assert.equal(typeof mid.max_residual, "number");
});

test("an old card is done only when every chain member completed on the card's round at consensus", () => {
  assert.equal(completeModelCard(snapshot()).model.all_done, true);
  assert.equal(completeModelCard(snapshot()).model.max_residual, 0.0004);
  assert.equal(completeModelCard(snapshot({ rounds: [10, 9] })).model.all_done, false);
  assert.equal(completeModelCard(snapshot({ converged: null })).model.all_done, false);
  assert.equal(completeModelCard(snapshot({ runState: "running" })).model.all_done, false);
  const lone = snapshot();
  lone.nodes[1].run_state = "running";
  assert.equal(completeModelCard(lone).model.all_done, false);
});

test("a current card, or a snapshot with no card, is left as it is", () => {
  const current = snapshot({ model: { all_done: false, max_residual: 2 } });
  assert.equal(completeModelCard(current), current);
  const none = { nodes: [] };
  assert.equal(completeModelCard(none), none);
});

test("the demo hub marks its page as a demo hub's, on every page path, and leaves the build's other files alone", async () => {
  const dist = fs.mkdtempSync(path.join(os.tmpdir(), "medchain-demo-page-"));
  fs.writeFileSync(path.join(dist, "index.html"), '<!doctype html>\n<html lang="en"><head></head><body></body></html>');
  fs.writeFileSync(path.join(dist, "app.js"), "<html>not a page</html>");
  const hub = startDemoHub({ port: 0, dist, recording: new URL("./demo-recording.json", import.meta.url).pathname });
  try {
    await new Promise((resolve) => (hub.server.listening ? resolve() : hub.server.once("listening", resolve)));
    const base = `http://127.0.0.1:${hub.server.address().port}`;
    for (const p of ["/", "/signin", "/app/network", "/demo"]) {
      const res = await fetch(base + p);
      assert.equal(res.status, 200, p);
      assert.match(res.headers.get("content-type"), /text\/html/, p);
      assert.match(await res.text(), /<html data-hub="demo" lang="en">/, p);
    }
    assert.equal(await (await fetch(`${base}/app.js`)).text(), "<html>not a page</html>");
  } finally {
    hub.close();
    fs.rmSync(dist, { recursive: true, force: true });
  }
});

test("markDemoPage marks only the <html> element", () => {
  assert.equal(markDemoPage("<!doctype html><html><body><htmlx></htmlx></body></html>"),
    '<!doctype html><html data-hub="demo"><body><htmlx></htmlx></body></html>');
});
