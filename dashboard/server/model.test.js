// node --test: the consensus model card's numbers (server/model.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { consensusModel } from "./model.js";

const node = (id) => ({ node_id: id, url: `https://${id}:8000` });
const model = (id, weights, extra = {}) => ({
  node_id: id, display_name: id.toUpperCase(), run_id: "run-1", run_state: "completed", round: 69, engine: "Q-GADMM",
  converged_round: 69, features: ["age", "intercept"], weights,
  held_out: { auc: 0.8, accuracy: 0.75, loss: 0.5, n_test: 10 }, ...extra,
});

test("the card averages the hospitals' models on the same run and weights their held-out scores", async () => {
  const models = {
    a: model("a", [1, 2], { held_out: { auc: 0.9, accuracy: 0.8, loss: 0.4, n_test: 30 } }),
    b: model("b", [1, 2.2], { round: 68, held_out: { auc: 0.7, accuracy: 0.6, loss: 0.6, n_test: 10 } }),
  };
  const out = await consensusModel([node("a"), node("b")], async (n) => models[n.node_id]);
  assert.equal(out.available, true);
  assert.equal(out.run_id, "run-1");
  assert.equal(out.round, 68, "the round every hospital has reached");
  assert.deepEqual(out.weights.map((w) => +w.toFixed(6)), [1, 2.1]);
  assert.ok(Math.abs(out.max_distance - 0.1) < 1e-9);
  assert.ok(Math.abs(out.held_out.auc - 0.85) < 1e-9, "weighted by each hospital's held-out patients");
  assert.equal(out.held_out.n_test, 40);
  assert.equal(out.hospitals, 2);
});

test("an unreachable hospital is listed, and a hospital on no run yet does not count", async () => {
  const out = await consensusModel([node("a"), node("b"), node("c")], async (n) => {
    if (n.node_id === "c") throw new Error("connect ECONNREFUSED");
    return n.node_id === "b" ? model("b", [0, 0], { run_id: null, round: null }) : model("a", [1, 2]);
  });
  assert.equal(out.hospitals, 1);
  assert.deepEqual(out.unreachable, [{ node_id: "c", detail: "connect ECONNREFUSED" }]);
});

test("no run yet: nothing to show", async () => {
  const out = await consensusModel([node("a")], async () => model("a", [0, 0], { run_id: null }));
  assert.equal(out.available, false);
});

test("a hospital first in line on another run with a different feature count never poisons the mean", async () => {
  const models = {
    a: model("a", [9, 9, 9], { run_id: "run-0" }),
    b: model("b", [1, 2]),
    c: model("c", [1, 2.2]),
  };
  const out = await consensusModel([node("a"), node("b"), node("c")], async (n) => models[n.node_id]);
  assert.equal(out.run_id, "run-1");
  assert.equal(out.hospitals, 2);
  assert.deepEqual(out.weights.map((w) => +w.toFixed(6)), [1, 2.1]);
  assert.ok(out.weights.every(Number.isFinite) && Number.isFinite(out.max_distance));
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
