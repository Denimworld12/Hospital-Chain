// node --test: what the Overview and the Start button make of a snapshot (src/overview.js): Start is disabled
// with a reason when it could only fail, the next action follows the network's state, attention lists problems.

import { test } from "node:test";
import assert from "node:assert/strict";
import { attention, clock, configuredEngines, keyNumbers, nextAction, offerStartAnyway, onlineHospitals, runStateLabel,
  startReadiness } from "./overview.js";

const node = (id, extra = {}) => ({
  node_id: `hospital-${id}`, display_name: `Hospital ${id.toUpperCase()}`, status: "alive", in_chain: true,
  current_round: 0, seconds_since_heartbeat: 1, ...extra,
});

function snap({ nodes = [], chain = nodes.map((n) => n.node_id), run = null, ...rest } = {}) {
  return { engine: "Q-GADMM (b=2)", nodes, topology: { chain, links: [], left: [] }, run, proofs: [], network_loss: [],
    comm: { round: 0, bytes_this_round: 0, failed_this_round: 0 }, ...rest };
}

test("a fresh network: Start is disabled, and the next action is to invite the first hospital", () => {
  const s = snap();
  assert.deepEqual(startReadiness(s), { ok: false, reason: "Needs 2 online hospitals (0 now)." });
  const next = nextAction(s);
  assert.equal(next.kind, "invite-first");
  assert.equal(next.to, "/app/join-codes");
  assert.deepEqual(attention(s), []);
});

test("one hospital online is not enough to start: invite one more", () => {
  const s = snap({ nodes: [node("a")] });
  assert.deepEqual(startReadiness(s), { ok: false, reason: "Needs 2 online hospitals (1 now)." });
  assert.equal(nextAction(s).kind, "invite-more");
  assert.match(nextAction(s).body, /Hospital A is online/);
});

test("only the chain's alive hospitals count as online", () => {
  const s = snap({
    nodes: [node("a"), node("b", { status: "down", seconds_since_heartbeat: 42 }), node("c", { in_chain: false })],
    chain: ["hospital-a", "hospital-b"],
  });
  assert.deepEqual(onlineHospitals(s).map((n) => n.node_id), ["hospital-a"]);
  assert.equal(startReadiness(s).ok, false);
  const next = nextAction(s);
  assert.equal(next.kind, "wait");
  assert.match(next.body, /Hospital B is down/);
  assert.deepEqual(attention(s), [{ key: "down-hospital-b", text: "Hospital B is down (no heartbeat for 42 s).", to: "/app/nodes" }]);
});

test("two online hospitals and no run: Start is ready and is the next action", () => {
  const s = snap({ nodes: [node("a"), node("b")] });
  assert.deepEqual(startReadiness(s), { ok: true, reason: null });
  const next = nextAction(s);
  assert.equal(next.kind, "start");
  assert.equal(next.title, "Start your first training run");
  assert.equal(next.start, true);
  assert.equal(next.disabled, false);
});

test("without the live connection Start waits, whatever the last snapshot said", () => {
  const s = snap({ nodes: [node("a"), node("b")] });
  assert.equal(startReadiness(s, "reconnecting").ok, false);
  assert.equal(startReadiness(null).ok, false);
  assert.equal(nextAction(null).kind, "connecting");
  assert.equal(nextAction(s, "reconnecting").disabled, true);
});

test("a running or paused run cannot be started again; the next action follows the run", () => {
  const nodes = [node("a", { current_round: 42 }), node("b", { current_round: 41 })];
  const running = snap({ nodes, run: { run_id: "r-7", state: "running", total_rounds: 200 } });
  assert.equal(startReadiness(running).ok, false);
  assert.match(startReadiness(running).reason, /r-7 is running/);
  assert.deepEqual([nextAction(running).kind, nextAction(running).title], ["running", "Training: round 42 of 200"]);
  const paused = snap({ nodes, run: { run_id: "r-7", state: "paused", total_rounds: 200 } });
  assert.equal(startReadiness(paused).ok, false);
  assert.equal(nextAction(paused).kind, "paused");
  const done = snap({ nodes, run: { run_id: "r-7", state: "completed", total_rounds: 200, missing: [] } });
  assert.equal(startReadiness(done).ok, true);
  assert.equal(nextAction(done).title, "Start another training run");
});

test("attention lists a failed run, hospitals missing from it, refused proofs and lost updates", () => {
  const s = snap({
    nodes: [node("a"), node("b")],
    run: { run_id: "r-8", state: "failed", total_rounds: 20, missing: [{ node_id: "hospital-c", display_name: "Hospital C" }] },
    proofs: [{ node_id: "hospital-a", display_name: "Hospital A", status: "rejected", rejection: "unknown key" },
      { node_id: "hospital-b", display_name: "Hospital B", status: "verified" }],
  });
  assert.deepEqual(attention(s).map((i) => i.key), ["run", "missing-hospital-c", "proof-hospital-a"]);
  assert.equal(attention(s)[2].text, "Hospital A's signed status was refused: unknown key");
  const lossy = snap({ nodes: [node("a"), node("b")], run: { run_id: "r-9", state: "running", total_rounds: 20 },
    comm: { round: 5, bytes_this_round: 10, failed_this_round: 2 } });
  assert.deepEqual(attention(lossy), [{ key: "failed", text: "2 updates failed to arrive in round 5.", to: "/app/communication" }]);
});

test("the key numbers: hospitals online, network loss, bytes this round, proofs verified", () => {
  const s = snap({
    nodes: [node("a"), node("b"), node("c", { status: "down" })],
    network_loss: [{ round: 1, loss: 0.69 }, { round: 2, loss: 0.4812 }],
    comm: { round: 2, bytes_this_round: 1234, failed_this_round: 0 },
    proofs: [{ node_id: "hospital-a", status: "verified" }, { node_id: "hospital-b", status: "stale" }],
  });
  assert.deepEqual(Object.fromEntries(keyNumbers(s).map((k) => [k.key, k.value])),
    { online: "2 / 3", loss: "0.481", bytes: "1,234", proofs: "1 / 2" });
  // with no run going, the byte count is the last round's
  assert.equal(keyNumbers(s).find((k) => k.key === "bytes").label, "Bytes, last round");
  assert.deepEqual(keyNumbers(null).map((k) => k.value), ["0 / 0", "-", "0", "0 / 0"]);
});

test("the engine for the next run is what the online hospitals are configured with, not the last run's", () => {
  // run 1 used gossip; every node was then switched to Q-GADMM and restarted
  const s = snap({
    nodes: [node("a", { engine: "Q-GADMM (b=2)" }), node("b", { engine: "Q-GADMM (b=2)" })],
    run: { run_id: "r-1", state: "completed", total_rounds: 20, engine: "naive gossip baseline", missing: [] },
    engine: "naive gossip baseline",
  });
  assert.deepEqual(configuredEngines(s), ["Q-GADMM (b=2)"]);
  assert.equal(startReadiness(s).ok, true);
});

test("hospitals on different engines cannot start a run, and Start says why", () => {
  const s = snap({ nodes: [node("a", { engine: "Q-GADMM (b=2)" }), node("b", { engine: "GADMM full precision" })] });
  assert.deepEqual(configuredEngines(s), ["Q-GADMM (b=2)", "GADMM full precision"]);
  const ready = startReadiness(s);
  assert.equal(ready.ok, false);
  assert.match(ready.reason, /different engines \(Q-GADMM \(b=2\), GADMM full precision\)/);
  assert.equal(nextAction(s).disabled, true);
  assert.doesNotMatch(nextAction(s).body, /ready to train/);
});

test("a hospital down in the middle of the chain: two are online, but a run would stall, so wait", () => {
  const s = snap({ nodes: [node("a"), node("b", { status: "down", seconds_since_heartbeat: 300 }), node("c")] });
  assert.equal(onlineHospitals(s).length, 2);
  const ready = startReadiness(s);
  assert.equal(ready.ok, false);
  assert.match(ready.reason, /^Hospital B is down: a run would stall at its neighbours and end without agreement\. .*or start anyway\.$/);
  assert.equal(ready.forceable, true, "the organiser may start anyway (the server asks for force too)");
  const next = nextAction(s);
  assert.equal(next.kind, "wait");
  assert.doesNotMatch(next.body, /ready to train/);
  assert.match(next.body, /Hospital B is down/);
});

test("a chain hospital that never sent a heartbeat has not reported yet (no made-up 0 s)", () => {
  const s = snap({ nodes: [node("a"), node("b")], chain: ["hospital-a", "hospital-b", "hospital-x"] });
  assert.deepEqual(attention(s).map((i) => i.text), ["hospital-x has not reported yet."]);
  const silent = snap({ nodes: [node("a"), node("b", { status: "down", seconds_since_heartbeat: null })] });
  assert.deepEqual(attention(silent).map((i) => i.text), ["Hospital B has not reported yet."]);
});

test("only a down hospital can be overridden: a running run or too few hospitals cannot", () => {
  assert.equal(startReadiness(snap({ nodes: [node("a")] })).forceable, undefined);
  const running = snap({ nodes: [node("a"), node("b", { status: "down" })], run: { run_id: "r-1", state: "running", total_rounds: 9 } });
  assert.equal(startReadiness(running).forceable, undefined);
});

test("a run that ended without agreement says so, in attention and in the next action (RV-U7)", () => {
  const s = snap({ nodes: [node("a"), node("b")],
    run: { run_id: "r-4", state: "ended_without_consensus", total_rounds: 400, missing: [] } });
  assert.deepEqual(attention(s), [{ key: "run", to: "/app/training",
    text: "Run r-4 ended without agreement: it used all 400 rounds and the hospitals still hold different models." }]);
  assert.match(nextAction(s).body, /^The last run, r-4, ended without agreement\. /);
  assert.equal(runStateLabel("ended_without_consensus"), "ended without agreement");
  assert.equal(runStateLabel("completed"), "completed");
  const done = snap({ nodes: [node("a"), node("b")], run: { run_id: "r-5", state: "completed", total_rounds: 400, missing: [] } });
  assert.deepEqual(attention(done), []);
});

test("hospitals on different engines cannot be forced past, even with one down", () => {
  const s = snap({ nodes: [node("a", { engine: "Q-GADMM (b=2)" }), node("b", { engine: "GADMM full precision" }),
    node("c", { status: "down", engine: "Q-GADMM (b=2)" })] });
  const ready = startReadiness(s);
  assert.match(ready.reason, /different engines/);
  assert.equal(ready.forceable, undefined);
  assert.equal(offerStartAnyway(ready, true), false, "not even when the server says a member is stale");
});

test("Start anyway is offered for a down hospital, or when the server found a member stale the snapshot missed", () => {
  const down = startReadiness(snap({ nodes: [node("a"), node("b", { status: "down" }), node("c")] }));
  assert.equal(offerStartAnyway(down), true);
  const fine = startReadiness(snap({ nodes: [node("a"), node("b")] }));
  assert.equal(offerStartAnyway(fine), false);
  assert.equal(offerStartAnyway(fine, true), true, "the server's 409 said force_available");
  assert.equal(offerStartAnyway(startReadiness(snap({ nodes: [node("a")] })), true), false);
});

test("R15: a run waiting for a hospital that dropped says for whom, since when, and that it goes on by itself", () => {
  const waiting = { for: ["st-marys"], names: { "st-marys": "St Mary's" }, since: 1797500000, gives_up_at: 1797507200,
    round: 186, wait_limit_s: 7200, reported_by: ["hospital-a", "hospital-c"] };
  const s = snap({ nodes: [node("a"), node("c")], run: { run_id: "r-13", state: "running", total_rounds: 400, waiting } });
  const next = nextAction(s);
  assert.equal(next.kind, "waiting");
  assert.equal(next.title, "Run r-13 is waiting for St Mary's");
  assert.equal(next.body, `Paused at round 186 since ${clock(1797500000)}; nothing is lost. It continues by itself when it `
    + `is back, and ends without agreement at ${clock(1797507200)} if not. To go on without it, remove it on Nodes; or `
    + "stop the run.");
  assert.equal(next.to, "/app/nodes");
  // a run with no open wait reads as before
  assert.equal(nextAction(snap({ nodes: [node("a"), node("c")],
    run: { run_id: "r-13", state: "running", total_rounds: 400, waiting: null } })).kind, "running");
  // Start stays refused while it waits: the run is still in progress
  assert.equal(startReadiness(s).ok, false);
});
