// node --test: which hospitals a dashboard button press is sent to (server/relay.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { prepareStart, relayTo, silentFor, startRefusal } from "./relay.js";

const CHAIN = ["a", "b", "c"].map((id) => ({ node_id: id, url: `https://${id}:8000` }));

function fakeChain({ dead = [], refuse = [] } = {}) {
  const calls = [];
  const post = async (node, payload) => {
    calls.push({ node: node.node_id, payload });
    if (dead.includes(node.node_id)) throw new Error("connect ECONNREFUSED");
    if (refuse.includes(node.node_id)) return { status: 403, data: { detail: "no" } };
    return { status: 200, data: { status: "stopped", node_id: node.node_id } };
  };
  return { calls, post };
}

test("stop reaches a hospital beyond a dead one, with one shared op_id", async () => {
  const { calls, post } = fakeChain({ dead: ["b"] });
  const out = await relayTo("stop", {}, CHAIN, post);
  assert.equal(out.status, 200);
  assert.deepEqual(calls.map((c) => c.node).sort(), ["a", "b", "c"]);
  const ops = new Set(calls.map((c) => c.payload.op_id));
  assert.equal(ops.size, 1);
  assert.match([...ops][0], /^stop-/);
  assert.equal(out.body.op_id, [...ops][0]);
  assert.equal(out.body.results.a.status, "stopped");
  assert.equal(out.body.results.c.status, "stopped");
  assert.equal(out.body.results.b.status, "unreachable");
});

test("stop that no hospital accepts is reported as a failure, per node", async () => {
  const { post } = fakeChain({ dead: ["a", "b", "c"] });
  const out = await relayTo("stop", {}, CHAIN, post);
  assert.equal(out.status, 502);
  assert.match(out.body.detail, /No hospital accepted/);
  assert.deepEqual(Object.keys(out.body.results).sort(), ["a", "b", "c"]);
});

test("each stop press gets a fresh op_id so a second press is not dropped as seen", async () => {
  const { calls, post } = fakeChain();
  await relayTo("stop", {}, CHAIN, post);
  await relayTo("stop", {}, CHAIN, post);
  assert.equal(new Set(calls.map((c) => c.payload.op_id)).size, 2);
});

test("start, pause and resume still go to the first member that answers", async () => {
  for (const action of ["start", "pause", "resume"]) {
    const { calls, post } = fakeChain({ dead: ["a"] });
    const out = await relayTo(action, { rounds: 5 }, CHAIN, post);
    assert.equal(out.status, 200);
    assert.equal(out.body.via, "b");
    assert.deepEqual(calls.map((c) => c.node), ["a", "b"]);
    assert.deepEqual(calls[1].payload, action === "start" ? { rounds: 5, initiated_by: "dashboard" } : {});
  }
});

test("no alive hospital is a 503", async () => {
  const out = await relayTo("stop", {}, [], fakeChain().post);
  assert.equal(out.status, 503);
});

// RV-U7: a friend ran Stop and closed the laptop; the organiser presses Start the next day.
const member = (id, age, extra = {}) => ({ node_id: id, display_name: id, epoch: 3, chain: ["hospital-a", "hospital-b", "hospital-c"],
                                           in_chain: true, seconds_since_heartbeat: age, ...extra });

test("start is refused while a chain member is stale, naming it and how long it has been silent", () => {
  const nodes = [member("hospital-a", 1), member("hospital-b", 2), member("hospital-c", 3 * 3600, { display_name: "St Mary's" })];
  const out = startRefusal(nodes, 7);
  assert.equal(out.status, 409);
  assert.equal(out.body.detail, "The run was not started. St Mary's has been offline for 3 h. A run started now would "
    + "wait for it at every round and end without an agreed model. Wait for it to come back, remove it from the network, "
    + "or start anyway: a forced start is recorded under your name.");
  assert.deepEqual(out.body.stale.map((n) => n.node_id), ["hospital-c"]);
  assert.equal(out.body.force_available, true);
});

test("a chain whose members are all fresh lets the start through", () => {
  assert.equal(startRefusal([member("hospital-a", 1), member("hospital-b", 7), member("hospital-c", 0.2)], 7), null);
});

test("a member the chain lists but that never sent a heartbeat counts as stale; one that left does not", () => {
  const nodes = [member("hospital-a", 1), member("hospital-b", 2)];  // hospital-c has no row at all
  const out = startRefusal(nodes, 7);
  assert.match(out.body.detail, /hospital-c has joined but has not connected yet/);
  const left = [member("hospital-a", 1, { chain: ["hospital-a", "hospital-b"], epoch: 4 }), member("hospital-b", 2),
                member("hospital-c", 3 * 3600, { in_chain: false })];
  assert.equal(startRefusal(left, 7), null, "a hospital that left the chain is not waited for");
});

test("several stale members are all named", () => {
  const nodes = [member("hospital-a", 1), member("hospital-b", 120), member("hospital-c", 40)];
  assert.match(startRefusal(nodes, 7).body.detail, new RegExp("^The run was not started\\. hospital-b has been offline "
    + "for 2 min and hospital-c is reconnecting \\(connection lost 40 s ago\\)\\. .*remove them from the network"));
});

test("silence reads in seconds, minutes or hours", () => {
  assert.equal(silentFor(12.4), "12 s");
  assert.equal(silentFor(240), "4 min");
  assert.equal(silentFor(3 * 3600 + 100), "3 h");
  assert.equal(silentFor(3 * 86400), "3 days");
});

test("a forced start tells the node who forced it past which stale members, so its audit log records it", async () => {
  const { calls, post } = fakeChain();
  const stale = [{ node_id: "hospital-c", display_name: "St Mary's", seconds_since_heartbeat: 10800 }];
  await relayTo("start", { rounds: 5, forced: { by: "admin", stale } }, CHAIN, post);
  assert.deepEqual(calls[0].payload, { rounds: 5, initiated_by: "dashboard (forced)", forced_by: "admin", forced_past: stale });
  calls.length = 0;
  await relayTo("start", { rounds: 5 }, CHAIN, post);
  assert.deepEqual(calls[0].payload, { rounds: 5, initiated_by: "dashboard" }, "an ordinary start carries no override");
});

test("prepareStart: refused past a stale member unless forced; a forced start says who forced it past whom", () => {
  const nodes = [member("hospital-a", 1), member("hospital-b", 2), member("hospital-c", 900, { display_name: "St Mary's" })];
  const refused = prepareStart(nodes, 7, { rounds: 5 }, "admin");
  assert.equal(refused.refused.status, 409);
  assert.equal(refused.body, undefined);
  assert.equal(prepareStart(nodes, 7, { rounds: 5, force: "yes" }, "admin").refused.status, 409, "only force: true forces");
  const forced = prepareStart(nodes, 7, { rounds: 5, force: true }, "admin");
  assert.equal(forced.refused, undefined);
  assert.deepEqual(forced.body.forced, { by: "admin",
    stale: [{ node_id: "hospital-c", display_name: "St Mary's", seconds_since_heartbeat: 900 }] });
  const fresh = [member("hospital-a", 1), member("hospital-b", 2), member("hospital-c", 3)];
  assert.deepEqual(prepareStart(fresh, 7, { rounds: 5, force: true }, "admin"), { body: { rounds: 5, force: true } },
    "nothing was overridden, so nothing is recorded as forced");
});

test("the 409 calls a member reconnecting up to 60 s and offline from just past it, like the console", () => {
  const at = (age) => startRefusal([member("hospital-a", 1), member("hospital-b", 2), member("hospital-c", age)], 7).body.detail;
  assert.match(at(60), /hospital-c is reconnecting \(connection lost 60 s ago\)/);
  assert.match(at(61), /hospital-c has been offline for 61 s/);
  assert.match(at(7.5), /hospital-c is reconnecting/);
});

test("three or more missing members read as a list: A, B and C", () => {
  const nodes = [member("hospital-a", 100), member("hospital-b", 200), member("hospital-c", 300)];
  assert.match(startRefusal(nodes, 7).body.detail,
    /^The run was not started\. hospital-a has been offline for 2 min, hospital-b has been offline for 3 min and hospital-c /);
});

test("silence over a day reads in hours until two days, then in days", () => {
  assert.equal(silentFor(86400), "24 h");
  assert.equal(silentFor(2 * 86400 - 3600), "47 h");
  assert.equal(silentFor(2 * 86400), "2 days");
});
