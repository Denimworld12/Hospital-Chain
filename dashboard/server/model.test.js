// node --test: the consensus model card (server/model.js). The hub sees status numbers while a run is on, and the
// weights of one hospital's final model only after every hospital on the run finished at consensus.

import { test } from "node:test";
import assert from "node:assert/strict";
import { CHAIN_MEMBERS_SQL, consensusModel, nodeStatus } from "./model.js";

const node = (id) => ({ node_id: id, url: `https://${id}:8000` });
// what a current node's GET /model answers: numbers only (no weights)
const status = (id, extra = {}) => ({
  node_id: id, display_name: id.toUpperCase(), run_id: "run-1", run_state: "running", round: 40, engine: "Q-GADMM",
  converged_round: null, max_residual: 0.02, consensus: false, final: false, features: ["age", "intercept"],
  held_out: { auc: 0.8, accuracy: 0.75, loss: 0.5, n_test: 10 }, ...extra,
});
const done = (id, extra = {}) => status(id, { run_state: "completed", round: 72, converged_round: 69,
                                              max_residual: 0.0004, consensus: true, ...extra });
const finalOf = (id, extra = {}) => ({ ...done(id, { final: true }), weights: [1, 2], ...extra });
// any array of numbers anywhere in the card (a weight vector, or anything shaped like one)
const numberArrays = (v) => (Array.isArray(v) && v.length && v.every((x) => typeof x === "number") ? [v]
  : v && typeof v === "object" ? Object.values(v).flatMap(numberArrays) : []);
// A getFinal (release + read the weights) that must not be called. consensusModel swallows its error into
// final_error, so each test asserts on the recorded calls: a release that should not happen fails the test.
const recorder = () => {
  const calls = [];
  const fn = async (n) => {
    calls.push(n.node_id);
    throw new Error("must not be called");
  };
  return { calls, fn };
};
const assertNoRelease = (rec, out) => {
  assert.deepEqual(rec.calls, [], "no hospital was released or asked for its weights");
  assert.equal(out.final_error, undefined);
  assert.equal(out.final, false);
  assert.equal(out.weights, null);
  assert.deepEqual(numberArrays(out), []);
};

test("mid-run the card carries status numbers only, and no hospital is asked for its weights", async () => {
  const models = {
    a: status("a", { held_out: { auc: 0.9, accuracy: 0.8, loss: 0.4, n_test: 30 } }),
    b: status("b", { round: 39, max_residual: 0.05, held_out: { auc: 0.7, accuracy: 0.6, loss: 0.6, n_test: 10 } }),
  };
  const rec = recorder();
  const out = await consensusModel([node("a"), node("b")], async (n) => models[n.node_id], rec.fn);
  assertNoRelease(rec, out);
  assert.equal(out.available, true);
  assert.equal(out.run_id, "run-1");
  assert.equal(out.round, 39, "the round every hospital has reached");
  assert.equal(out.max_residual, 0.05);
  assert.equal(out.final, false);
  assert.equal(out.weights, null);
  assert.deepEqual(numberArrays(out), [], "no weight array anywhere in the card");
  assert.ok(Math.abs(out.held_out.auc - 0.85) < 1e-9, "weighted by each hospital's held-out patients");
  assert.equal(out.held_out.n_test, 40);
  assert.equal(out.hospitals, 2);
});

test("a weight array a node sends mid-run is never passed on", async () => {
  const rec = recorder();
  const out = await consensusModel([node("a")], async () => status("a", { weights: [1, 2] }), rec.fn);
  assertNoRelease(rec, out);
});

test("after every hospital finished at consensus, one hospital is released and read, once per run", async () => {
  const calls = [];
  const finals = new Map();
  const get = async (n) => done(n.node_id);
  const getFinal = async (n, runId) => {
    calls.push([n.node_id, runId]);
    return finalOf(n.node_id);
  };
  const out = await consensusModel([node("a"), node("b")], get, getFinal, finals);
  assert.deepEqual(calls, [["a", "run-1"]], "only one hospital is asked, for this run");
  assert.equal(out.final, true);
  assert.equal(out.run_state, "completed");
  assert.deepEqual(out.weights, [1, 2]);
  assert.equal(out.final_from.node_id, "a");
  const again = await consensusModel([node("a"), node("b")], get, getFinal, finals);
  assert.deepEqual(calls.length, 1, "the next poll reuses the final model instead of fetching it again");
  assert.deepEqual(again.weights, [1, 2]);
});

test("a lone hospital that stopped early is never asked while the others still run (a forged stop)", async () => {
  const models = { a: status("a", { round: 19 }), b: status("b", { round: 19 }),
                   d: done("d", { round: 16, converged_round: 15 }) };
  const rec = recorder();
  const out = await consensusModel([node("a"), node("b"), node("d")], async (n) => models[n.node_id], rec.fn);
  assertNoRelease(rec, out);
  assert.equal(out.run_state, "mixed", "the card does not call the run running or completed when it is neither");
});

// Each case breaks exactly one condition of the all-done gate; everything else says "done".
for (const [name, models, extra] of [
  ["hospitals stopped on different rounds", { a: done("a"), b: done("b", { round: 73 }) }, []],
  ["a hospital in the chain cannot be reached", { a: done("a"), b: done("b") }, ["c"]],
  ["a hospital completed without consensus",
    { a: done("a"), b: done("b", { consensus: false, converged_round: null }) }, []],
  ["a hospital on the same round is still running", { a: done("a"), b: done("b", { run_state: "running" }) }, []],
  ["a hospital was stopped", { a: done("a"), b: done("b", { run_state: "stopped", consensus: false }) }, []],
  ["a hospital in the chain is on no run", { a: done("a"), b: done("b"), c: status("c", { run_id: null }) }, []],
  ["a hospital in the chain is on another run", { a: done("a"), b: done("b"), c: done("c", { run_id: "run-0" }) }, []],
]) {
  test(`no release when ${name}`, async () => {
    const ids = [...Object.keys(models), ...extra];
    const rec = recorder();
    const out = await consensusModel(ids.map(node), async (n) => {
      if (!models[n.node_id]) throw new Error("connect ECONNREFUSED");
      return models[n.node_id];
    }, rec.fn);
    assertNoRelease(rec, out);
    assert.equal(out.all_done, false);
  });
}

test("the same hospitals all done do get released: the cases above differ from it in one condition only", async () => {
  const calls = [];
  const out = await consensusModel([node("a"), node("b")], async (n) => done(n.node_id), async (n) => {
    calls.push(n.node_id);
    return finalOf(n.node_id);
  });
  assert.deepEqual(calls, ["a"]);
  assert.equal(out.all_done, true);
  assert.equal(out.final, true);
});

test("an error releasing or reading the final model fails closed: no weights, and the error is shown", async () => {
  for (const getFinal of [async () => { throw new Error("answered 409"); }, async () => ({ run_id: "run-1" }),
    async () => finalOf("a", { weights: "1,2" })]) {
    const finals = new Map();
    const out = await consensusModel([node("a"), node("b")], async (n) => done(n.node_id), getFinal, finals);
    assert.equal(out.final, false);
    assert.equal(out.weights, null);
    assert.equal(finals.size, 0, "nothing kept, so the next poll tries again instead of showing a bad model");
  }
});

test("a run that ended without consensus publishes no model", async () => {
  const rec = recorder();
  const out = await consensusModel([node("a")], async () => status("a", { run_state: "completed" }), rec.fn);
  assertNoRelease(rec, out);
});

test("an older node is read through /status only, never /model, and never chosen as the source", async () => {
  const paths = [];
  const fetchJson = async (n, path) => {
    paths.push(`${n.node_id}${path}`);
    if (path !== "/status") return done(n.node_id);
    return n.node_id === "old"
      ? { node_id: "old", run_id: "run-1", run_state: "completed", current_round: 72, converged_round: 69 }
      : { node_id: n.node_id, model_api: 2 };
  };
  const old = await nodeStatus(node("old"), fetchJson);
  assert.equal(old.legacy, true);
  assert.deepEqual(numberArrays(old), []);
  const cur = await nodeStatus(node("new"), fetchJson);
  assert.equal(cur.consensus, true);
  assert.deepEqual(paths, ["old/status", "new/status", "new/model"], "the older node is never asked for /model");
  const rec = recorder();
  const out = await consensusModel([node("old"), node("new")], (n) => nodeStatus(n, fetchJson), rec.fn);
  assert.deepEqual(out.older_versions, ["old"]);
  assertNoRelease(rec, out); // an older node cannot show it finished at consensus by its own state
});

test("an unreachable hospital is listed, and a hospital on no run yet does not count", async () => {
  const out = await consensusModel([node("a"), node("b"), node("c")], async (n) => {
    if (n.node_id === "c") throw new Error("connect ECONNREFUSED");
    return n.node_id === "b" ? status("b", { run_id: null, round: null }) : status("a");
  });
  assert.equal(out.hospitals, 1);
  assert.deepEqual(out.unreachable, [{ node_id: "c", detail: "connect ECONNREFUSED" }]);
});

test("no run yet: nothing to show", async () => {
  const out = await consensusModel([node("a")], async () => status("a", { run_id: null }));
  assert.equal(out.available, false);
});

test("a final model from another run is not shown", async () => {
  const out = await consensusModel([node("a")], async () => done("a"),
    async () => finalOf("a", { run_id: "run-0", weights: [9, 9] }));
  assert.equal(out.final, false);
  assert.equal(out.weights, null);
});

test("a run any hospital ended without agreement is shown as such on the card (RV-U7)", async () => {
  const ended = { run_state: "ended_without_consensus", converged_round: null, round: 400 };
  const models = { a: done("a", { round: 400 }), b: status("b", ended) };
  const rec = recorder();
  const out = await consensusModel([node("a"), node("b")], async (n) => models[n.node_id], rec.fn);
  assert.equal(out.run_state, "ended_without_consensus");
  assert.equal(out.converged_round, null);
  assertNoRelease(rec, out);
  const agreed = await consensusModel([node("a")], async () => done("a"), async () => finalOf("a"));
  assert.equal(agreed.run_state, "completed");
});

test("a split end (one hospital agreed at round 398, one ended without) shows no consensus round on the card", async () => {
  const models = {
    a: done("a", { converged_round: 398, round: 400 }),
    b: status("b", { run_state: "ended_without_consensus", converged_round: null, round: 400 }),
  };
  const out = await consensusModel([node("a"), node("b")], async (n) => models[n.node_id], recorder().fn);
  assert.equal(out.run_state, "ended_without_consensus");
  assert.equal(out.converged_round, null, "no green 'Consensus at round 398' beside 'Ended without agreement'");
  const agreed = await consensusModel([node("a")], async () => models.a, async () => finalOf("a"));
  assert.equal(agreed.converged_round, 398);
});

test("the gate counts every chain member, a quiet one too: no heartbeat filter on the hospitals it asks", () => {
  assert.doesNotMatch(CHAIN_MEMBERS_SQL, /heartbeat|interval|now\(\)/i);
  assert.match(CHAIN_MEMBERS_SQL, /in_chain IS NOT FALSE/);
});

test("a final model read when every hospital was done stays shown, and is not fetched again", async () => {
  const finals = new Map([["run-1", { weights: [1, 2], features: ["age", "intercept"], final_from: { node_id: "a" } }]]);
  const rec = recorder();
  // a hospital that joined after the run is on no run: the gate is closed, but the earlier final model stays
  const out = await consensusModel([node("a"), node("b"), node("e")],
    async (n) => (n.node_id === "e" ? status("e", { run_id: null }) : done(n.node_id)), rec.fn, finals);
  assert.deepEqual(rec.calls, []);
  assert.equal(out.final, true);
  assert.deepEqual(out.weights, [1, 2]);
});

test("a dead hospital keeps the gate closed until the organiser removes it; a live one still running keeps it closed", async () => {
  // the hospitals the gate asks are CHAIN_MEMBERS_SQL's rows: the organiser's removal (the directory) marks a gone
  // hospital's row out of the chain, so it is no longer among them
  const dead = async (n) => {
    if (n.node_id === "c") throw new Error("connect ETIMEDOUT");
    return done(n.node_id);
  };
  const rec = recorder();
  assertNoRelease(rec, await consensusModel([node("a"), node("b"), node("c")], dead, rec.fn));
  const calls = [];
  const after = await consensusModel([node("a"), node("b")], dead, async (n) => {
    calls.push(n.node_id);
    return finalOf(n.node_id);
  });
  assert.deepEqual(calls, ["a"], "removed: the agreed model is released and read");
  assert.equal(after.final, true);
  const live = recorder();
  const gated = await consensusModel([node("a"), node("b"), node("c")],
    async (n) => (n.node_id === "c" ? status("c", { round: 72 }) : done(n.node_id)), live.fn);
  assertNoRelease(live, gated);
});
