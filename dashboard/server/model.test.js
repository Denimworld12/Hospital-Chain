// node --test: the consensus model card (server/model.js). The hub sees status numbers while a run is on and the
// weights of one hospital's final model only after the run has finished at consensus.

import { test } from "node:test";
import assert from "node:assert/strict";
import { consensusModel } from "./model.js";

const node = (id) => ({ node_id: id, url: `https://${id}:8000` });
// what a node's GET /model answers: numbers only (no weights)
const status = (id, extra = {}) => ({
  node_id: id, display_name: id.toUpperCase(), run_id: "run-1", run_state: "running", round: 40, engine: "Q-GADMM",
  converged_round: null, max_residual: 0.02, final: false, features: ["age", "intercept"],
  held_out: { auc: 0.8, accuracy: 0.75, loss: 0.5, n_test: 10 }, ...extra,
});
const done = (id, extra = {}) => status(id, { run_state: "completed", round: 69, converged_round: 69,
                                              max_residual: 0.0004, final: true, ...extra });
// any array of numbers anywhere in the card (a weight vector, or anything shaped like one)
const numberArrays = (v) => (Array.isArray(v) && v.length && v.every((x) => typeof x === "number") ? [v]
  : v && typeof v === "object" ? Object.values(v).flatMap(numberArrays) : []);

test("mid-run the card carries status numbers only, and no hospital is asked for its weights", async () => {
  const finals = [];
  const models = {
    a: status("a", { held_out: { auc: 0.9, accuracy: 0.8, loss: 0.4, n_test: 30 } }),
    b: status("b", { round: 39, max_residual: 0.05, held_out: { auc: 0.7, accuracy: 0.6, loss: 0.6, n_test: 10 } }),
  };
  const out = await consensusModel([node("a"), node("b")], async (n) => models[n.node_id],
    async (n) => { finals.push(n.node_id); return {}; });
  assert.deepEqual(finals, [], "no weights are requested while the run is on");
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
  const out = await consensusModel([node("a")], async () => status("a", { weights: [1, 2] }), async () => {
    throw new Error("must not be called");
  });
  assert.deepEqual(numberArrays(out), []);
});

test("after the run finished at consensus, one hospital's final model is fetched and shown, not a mean", async () => {
  const finals = [];
  const out = await consensusModel([node("a"), node("b")], async (n) => done(n.node_id), async (n) => {
    finals.push(n.node_id);
    return { ...done(n.node_id), weights: [1, 2] };
  });
  assert.deepEqual(finals, ["a"], "only one hospital is asked for weights");
  assert.equal(out.final, true);
  assert.deepEqual(out.weights, [1, 2]);
  assert.equal(out.final_from.node_id, "a");
  assert.equal(out.converged_round, 69);
});

test("a run that ended without consensus publishes no model", async () => {
  const out = await consensusModel([node("a")], async () => status("a", { run_state: "completed" }), async () => {
    throw new Error("must not be called");
  });
  assert.equal(out.final, false);
  assert.equal(out.weights, null);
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
    async () => ({ ...done("a", { run_id: "run-0" }), weights: [9, 9] }));
  assert.equal(out.final, false);
  assert.equal(out.weights, null);
});

test("a run any hospital ended without agreement is shown as such on the card (RV-U7)", async () => {
  const ended = { run_state: "ended_without_consensus", converged_round: null, round: 400 };
  const models = { a: model("a", [1, 2], { ...ended, run_state: "completed" }), b: model("b", [3, 4], ended) };
  const out = await consensusModel([node("a"), node("b")], async (n) => models[n.node_id]);
  assert.equal(out.run_state, "ended_without_consensus");
  assert.equal(out.converged_round, null);
  const agreed = await consensusModel([node("a")], async () => model("a", [1, 2]));
  assert.equal(agreed.run_state, "completed");
});

test("a split end (one hospital agreed at round 398, one ended without) shows no consensus round on the card", async () => {
  const models = {
    a: model("a", [1, 2], { run_state: "completed", converged_round: 398, round: 400 }),
    b: model("b", [3, 4], { run_state: "ended_without_consensus", converged_round: null, round: 400 }),
  };
  const out = await consensusModel([node("a"), node("b")], async (n) => models[n.node_id]);
  assert.equal(out.run_state, "ended_without_consensus");
  assert.equal(out.converged_round, null, "no green 'Consensus at round 398' beside 'Ended without agreement'");
  const agreed = await consensusModel([node("a")], async () => models.a);
  assert.equal(agreed.converged_round, 398);
});
