// How a button press reaches the chain. Start, pause and resume go to the first alive member that
// answers and that node floods them on. Stop goes to every alive member with one shared op_id, so a
// hospital beyond a dead neighbour stops too; each node drops the copies it has already seen.
// `post(node, payload)` sends one request and resolves to { status, data } (or throws).

import crypto from "node:crypto";
import { currentTopology } from "./snapshot.js";

// "2 days", "3 h", "4 min", "12 s": how long a hospital has been silent, for a sentence (the same steps as the
// console's agoText, src/memberStatus.js).
export function silentFor(seconds) {
  if (seconds >= 2 * 86400) return `${Math.round(seconds / 86400)} days`;
  if (seconds >= 5400) return `${Math.round(seconds / 3600)} h`;
  if (seconds >= 90) return `${Math.round(seconds / 60)} min`;
  return `${Math.round(seconds)} s`;
}

// A silent member in words, matching the console's status (src/memberStatus.js): reconnecting for the first
// minute, offline after that, and "not connected yet" for one never heard from. Durations only: the 409 is
// written on the hub, with no browser clock to show a time of day in.
function memberSilence(seconds) {
  if (seconds == null) return "has joined but has not connected yet";
  if (seconds <= 60) return `is reconnecting (connection lost ${silentFor(seconds)} ago)`;
  return `has been offline for ${silentFor(seconds)}`;
}

// "A", "A and B", "A, B and C"
function listed(words) {
  return words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}

// Start's guard (usability finding RV-U7): a chain member that has stopped sending heartbeats, such as a laptop
// that ran Stop and was closed, would make its neighbours wait at every round, and the run would use up its round
// limit without the hospitals ever agreeing. So Start is refused while any chain member is stale, unless the
// organiser forces it. `nodes` are rows of the nodes table with seconds_since_heartbeat; returns null when the
// start may go ahead, else { status, body } to answer with.
export function startRefusal(nodes, staleAfter) {
  const { chain } = currentTopology(nodes);
  const stale = chain
    .map((id) => nodes.find((n) => n.node_id === id) || { node_id: id, seconds_since_heartbeat: null })
    .filter((n) => n.seconds_since_heartbeat == null || n.seconds_since_heartbeat > staleAfter)
    .map((n) => ({ node_id: n.node_id, display_name: n.display_name || n.node_id,
                   seconds_since_heartbeat: n.seconds_since_heartbeat ?? null }));
  if (!stale.length) return null;
  const said = stale.map((n) => `${n.display_name} ${memberSilence(n.seconds_since_heartbeat)}`);
  const it = stale.length === 1 ? "it" : "them";
  return {
    status: 409,
    body: {
      detail: `The run was not started. ${listed(said)}. A run started now would wait for ${it} at every round and `
        + `end without an agreed model. Wait for ${it} to come back, remove ${it} from the network, or start `
        + "anyway: a forced start is recorded under your name.",
      stale,
      force_available: true,
    },
  };
}

// A Start press, before it is relayed: { refused } (the 409 to answer with) while a chain member is stale and the
// organiser did not force it; else { body } to relay, which for a forced start says who forced it past which stale
// members (`user` is the logged-in admin, from the session), so the node that takes it records that in its audit log.
export function prepareStart(nodes, staleAfter, body, user) {
  const refused = startRefusal(nodes, staleAfter);
  if (!refused) return { body };
  if (body.force !== true) return { refused };
  return { body: { ...body, forced: { by: user, stale: refused.body.stale } } };
}

export async function relayTo(action, body, nodes, post) {
  if (!nodes.length) return { status: 503, body: { detail: "No hospital node is alive." } };
  if (action === "stop") return stopAll(nodes, post);
  const payload = action !== "start" ? {}
    : body.forced ? { rounds: body.rounds, initiated_by: "dashboard (forced)", forced_by: body.forced.by,
                      forced_past: body.forced.stale }
      : { rounds: body.rounds, initiated_by: "dashboard" };
  let last = null;
  for (const node of nodes) {
    const out = await attempt(node, payload, post);
    if (out.ok) return { status: out.status, body: { via: node.node_id, ...out.data } };
    last = { status: out.status, body: out.error ? { detail: out.error } : { via: node.node_id, ...out.data } };
  }
  return last;
}

async function stopAll(nodes, post) {
  const payload = { op_id: `stop-${crypto.randomBytes(6).toString("hex")}`, origin: "dashboard" };
  const outs = await Promise.all(nodes.map((node) => attempt(node, payload, post)));
  const results = Object.fromEntries(
    nodes.map((node, i) => [node.node_id, outs[i].error ? { status: "unreachable", detail: outs[i].error }
                                                          : { http: outs[i].status, ...outs[i].data }]),
  );
  const ok = outs.some((o) => o.ok);
  return {
    status: ok ? 200 : outs.at(-1).error ? 502 : outs.at(-1).status,
    body: ok ? { status: "stopped", op_id: payload.op_id, results }
             : { detail: "No hospital accepted the stop.", op_id: payload.op_id, results },
  };
}

async function attempt(node, payload, post) {
  try {
    const { status, data } = await post(node, payload);
    return { ok: (status >= 200 && status < 300) || status === 409, status, data };
  } catch (err) {
    return { ok: false, status: 502, error: `${node.node_id} unreachable: ${err.message}` };
  }
}
