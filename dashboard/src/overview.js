// What the Overview and the Start button make of a snapshot: who is online, whether a run can start (and if
// not, why), the next thing for the organiser to do, and what needs attention. Pure functions only: no React,
// no window, so node --test covers them. Every sentence names hospitals and says what will happen and what the
// organiser can do; member status words come from memberStatus.js ("Offline since 09:12 (3 h ago)").

import { memberStatus, snapshotTime } from "./memberStatus.js";

// A run needs two hospitals in the chain: a node alone in it refuses to start ("a run needs another hospital").
export const MIN_HOSPITALS = 2;

const ACTIVE = new Set(["running", "paused"]);

// The chain's hospitals that are alive: the ones server/index.js relays a Start to.
export function onlineHospitals(snapshot) {
  const chain = snapshot?.topology?.chain || [];
  return (snapshot?.nodes || []).filter((n) => n.status === "alive" && n.in_chain !== false
    && (!chain.length || chain.includes(n.node_id)));
}

// The chain's hospitals in chain order, alive or not.
export function chainHospitals(snapshot) {
  const nodes = snapshot?.nodes || [];
  const chain = snapshot?.topology?.chain || [];
  if (!chain.length) return nodes.filter((n) => n.in_chain !== false);
  return chain.map((id) => nodes.find((n) => n.node_id === id)
    || { node_id: id, display_name: id, status: "down", seconds_since_heartbeat: null });
}

// The engines the online hospitals are configured with (each node reports its own, from its config), in chain
// order without repeats: what a run started now would use. Not snapshot.engine, which prefers the last run's.
export function configuredEngines(snapshot) {
  return [...new Set(onlineHospitals(snapshot).map((n) => n.engine).filter(Boolean))];
}

const name = (n) => n.display_name || n.node_id;

// The chain's hospitals that are not online: a run would wait for them at every round.
export function downHospitals(snapshot) {
  return chainHospitals(snapshot).filter((n) => n.status !== "alive");
}

const itThem = (list) => (list.length === 1 ? "it" : "them");

// "A", "A and B", "A, B and C"
function listed(words) {
  return words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}

// Who a title names: the hospitals themselves, or their count once there are more than three (a long list of
// names in the display font fills a phone screen).
function named(list) {
  return list.length > 3 ? `${list.length} hospitals` : listed(list.map(name));
}

// What the hospitals not online have to do before a run can start: "connect" for members that never have,
// "come back" for members that went quiet, "connect or come back" for a mix.
function comeBack(snapshot, down) {
  const now = snapshotTime(snapshot);
  const fresh = down.filter((n) => memberStatus(n, now).state === "not-connected").length;
  return fresh === down.length ? "connect" : fresh ? "connect or come back" : "come back";
}

// "St Mary's has been offline since 09:12 (3 h ago)", one clause per hospital that is not online.
function whoIsMissing(snapshot, down) {
  const now = snapshotTime(snapshot);
  return listed(down.map((n) => `${name(n)} ${memberStatus(n, now).sentence}`));
}

// The reason a run cannot start past hospitals that are not online, and the three ways forward. A member that is
// only reconnecting is likely back in a moment, so the sentence leads with waiting.
function missingReason(snapshot, down) {
  const now = snapshotTime(snapshot);
  const allReconnecting = down.every((n) => memberStatus(n, now).state === "reconnecting");
  const lead = allReconnecting ? `Waiting a moment for ${listed(down.map(name))}. ` : "";
  return `${lead}${whoIsMissing(snapshot, down)}. A run started now would wait for ${itThem(down)} at every round `
    + `and end without an agreed model. Wait for ${itThem(down)} to ${comeBack(snapshot, down)}, remove `
    + `${itThem(down)} from the network, or start anyway.`;
}

// A run state in words: "ended_without_consensus" (the round limit came before the hospitals agreed) reads as
// what it means; the rest are already words.
export function runStateLabel(state) {
  return state === "ended_without_consensus" ? "ended without agreement" : state || "idle";
}

export function runActive(snapshot) {
  return !!snapshot?.run && ACTIVE.has(snapshot.run.state);
}

// Whether Start can be pressed now: { ok, reason, forceable }. A button that can only fail is disabled, and says
// why. A hospital that is not online is the one reason the organiser may override (forceable): the server refuses
// that start too unless it is forced, because the run would wait for that hospital and end without agreement
// (RV-U7). The guard and its threshold are the server's (server/relay.js); only the words live here.
export function startReadiness(snapshot, connection = "live") {
  if (!snapshot || connection !== "live") {
    return { ok: false, reason: "Waiting for the live connection to the hub. Start comes back once it answers." };
  }
  if (runActive(snapshot)) {
    return { ok: false, reason: `Run ${snapshot.run.run_id} is ${snapshot.run.state}. Stop it before starting another.` };
  }
  const online = onlineHospitals(snapshot).length;
  if (online < MIN_HOSPITALS) {
    return { ok: false, reason: `A run needs at least ${MIN_HOSPITALS} hospitals online; ${online || "none"} `
      + `${online === 1 ? "is" : "are"} online now.` };
  }
  // checked before the hospitals that are not online: a forced start must not skip it
  const engines = configuredEngines(snapshot);
  if (engines.length > 1) {
    return { ok: false, reason: `The hospitals are set up with different engines (${engines.join(", ")}), and a `
      + "run needs them all to use the same one. Set the same engine: and bits: on every hospital and restart them." };
  }
  const down = downHospitals(snapshot);
  if (down.length) return { ok: false, forceable: true, reason: missingReason(snapshot, down) };
  return { ok: true, reason: null };
}

// Whether the Start dialog offers "Start anyway": when the snapshot shows a hospital that is not online
// (forceable), or when the snapshot saw no problem but the server's 409 said a member had just gone quiet
// (force_available). Never past any
// other reason, such as hospitals on different engines.
export function offerStartAnyway(ready, serverForceable = false) {
  return !!ready.forceable || (ready.ok && serverForceable === true);
}

// "10:41": a node's wall-clock seconds as the viewer's local time
export const clock = (epochS) => new Date(epochS * 1000).toTimeString().slice(0, 5);

// R15: the run holds for a hospital that stopped answering (snapshot.run.waiting, server/snapshot.js waitingFrom).
export function waitingAction(run) {
  const w = run.waiting;
  const who = w.for.map((id) => w.names?.[id] || id);
  const one = who.length === 1;
  const since = w.since != null ? ` since ${clock(w.since)}` : "";
  const until = w.gives_up_at != null ? `, and ends without agreement at ${clock(w.gives_up_at)} if not` : "";
  return { kind: "waiting", title: `Run ${run.run_id} is waiting for ${who.join(", ")}`,
    body: `Paused at round ${w.round}${since}; nothing is lost. It continues by itself when ${one ? "it is" : "they are"} `
      + `back${until}. To go on without ${one ? "it" : "them"}, remove ${one ? "it" : "them"} from the network, or stop the run.`,
    to: "/app/nodes", cta: "See the hospitals" };
}

// The one thing to do next: { kind, title, body, to? (a page), start? (opens the Start dialog), forceable? (the
// organiser may open the Start dialog to start anyway) }.
export function nextAction(snapshot, connection = "live") {
  if (!snapshot) {
    return { kind: "connecting", title: "Connecting to the hub", body: "The live view appears once the hub answers." };
  }
  const run = snapshot.run;
  const round = Math.max(0, ...onlineHospitals(snapshot).map((n) => n.current_round || 0));
  if (run?.waiting && ACTIVE.has(run.state)) return waitingAction(run);
  if (run?.state === "running") {
    return { kind: "running", title: `Training: round ${round} of ${run.total_rounds}`,
      body: `Run ${run.run_id} is training. Watch how close the hospitals are to agreeing on the training monitor.`,
      to: "/app/training", cta: "Open the training monitor" };
  }
  if (run?.state === "paused") {
    return { kind: "paused", title: `Run ${run.run_id} is paused`,
      body: `It stopped at round ${round} of ${run.total_rounds} and keeps its progress. Resume or stop it from `
        + "the bar above.",
      to: "/app/training", cta: "Open the training monitor" };
  }
  const registered = (snapshot.nodes || []).length;
  const online = onlineHospitals(snapshot);
  if (registered === 0) {
    return { kind: "invite-first", title: "Invite your first hospital",
      body: "Create a one-time join code and send it to the hospital with the install command. "
        + "The hospital appears here about 5 minutes after its installer starts.",
      to: "/app/join-codes", cta: "Create a join code" };
  }
  const down = downHospitals(snapshot);
  if (down.length) {
    // "or start anyway" only when Start anyway is really there: another reason (too few hospitals online,
    // different engines, no live connection) blocks a forced start too, and then the body says that reason
    const ready = startReadiness(snapshot, connection);
    const verb = comeBack(snapshot, down);
    const ways = ready.forceable
      ? `Wait for ${itThem(down)} to ${verb}, remove ${itThem(down)} from the network, or start anyway.`
      : `Wait for ${itThem(down)} to ${verb}, or remove ${itThem(down)} from the network. ${ready.reason || ""}`.trim();
    return { kind: "wait", title: `Waiting for ${named(down)} to ${verb === "connect" ? "connect" : `${verb} online`}`,
      body: `${whoIsMissing(snapshot, down)}. A run started now would wait for ${itThem(down)} at every round. ${ways}`,
      to: "/app/nodes", cta: "See the hospitals", forceable: ready.forceable === true };
  }
  if (online.length < MIN_HOSPITALS) {
    return { kind: "invite-more", title: "Invite one more hospital",
      body: `A run needs at least ${MIN_HOSPITALS} hospitals online; ${online.length ? name(online[0]) : "none"} `
        + `${online.length === 1 ? "is" : "are"} online so far.`,
      to: "/app/join-codes", cta: "Create a join code" };
  }
  const ready = startReadiness(snapshot, connection);
  const last = run ? `The last run, ${run.run_id}, ${runStateLabel(run.state)}. ` : "";
  const body = ready.ok ? `${online.length} hospitals are online and ready to train.`
    : `${online.length} hospitals are online.`;
  return { kind: "start", title: run ? "Start another training run" : "Start your first training run",
    body: `${last}${body}`, start: true, disabled: !ready.ok, reason: ready.reason };
}

// What the organiser should look at: [{ key, text, to }], most serious first.
export function attention(snapshot) {
  if (!snapshot) return [];
  const items = [];
  const run = snapshot.run;
  if (run && ["failed", "stalled"].includes(run.state)) {
    items.push({ key: "run", to: "/app/audit", text: run.state === "failed"
      ? `Run ${run.run_id} failed. The activity log says where it stopped.`
      : `Run ${run.run_id} stalled: no online hospital is working on it any more.` });
  }
  if (run?.state === "ended_without_consensus") {
    items.push({ key: "run", text: `Run ${run.run_id} ended without agreement: it used all ${run.total_rounds} rounds `
      + "and the hospitals still hold different models.", to: "/app/training" });
  }
  for (const n of run?.missing || []) {
    items.push({ key: `missing-${n.node_id}`, text: `${name(n)} never took part in run ${run.run_id}, so the model `
      + "did not learn from its patients.", to: "/app/training" });
  }
  const now = snapshotTime(snapshot);
  for (const n of chainHospitals(snapshot)) {
    if (n.status !== "alive") {
      items.push({ key: `down-${n.node_id}`, text: `${name(n)} ${memberStatus(n, now).sentence}.`, to: "/app/nodes" });
    }
  }
  for (const p of snapshot.proofs || []) {
    if (p.status === "rejected") {
      items.push({ key: `proof-${p.node_id}`, text: `${name(p)}'s signed check-in was refused${p.rejection ? `: ${p.rejection}` : "."}`,
        to: "/app/nodes" });
    }
  }
  const failed = snapshot.comm?.failed_this_round || 0;
  if (runActive(snapshot) && failed > 0) {
    items.push({ key: "failed", text: `${failed} update${failed === 1 ? "" : "s"} did not arrive in round ${snapshot.comm.round}.`,
      to: "/app/communication" });
  }
  return items;
}

// The four numbers at the top of the Overview.
export function keyNumbers(snapshot) {
  const online = onlineHospitals(snapshot).length;
  const chain = chainHospitals(snapshot).length;
  const loss = snapshot?.network_loss?.at(-1)?.loss;
  const proofs = snapshot?.proofs || [];
  return [
    { key: "online", label: "Hospitals online", value: `${online} / ${chain}` },
    { key: "loss", label: "Network loss", value: loss == null ? "-" : loss.toFixed(3) },
    { key: "bytes", label: runActive(snapshot) ? "Bytes this round" : "Bytes, last round", value: (snapshot?.comm?.bytes_this_round || 0).toLocaleString("en-US") },
    { key: "proofs", label: "Proofs verified", value: `${proofs.filter((p) => p.status === "verified").length} / ${proofs.length}` },
  ];
}
