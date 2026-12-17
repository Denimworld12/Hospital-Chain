// What the Overview and the Start button make of a snapshot: who is online, whether a run can start (and if
// not, why), the next thing for the organiser to do, and what needs attention. Pure functions only: no React,
// no window, so node --test covers them.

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

// The chain's hospitals that are down: a run would stall at their neighbours.
export function downHospitals(snapshot) {
  return chainHospitals(snapshot).filter((n) => n.status !== "alive");
}

const isAre = (list) => (list.length === 1 ? "is" : "are");

// A run state in words: "ended_without_consensus" (the round limit came before the hospitals agreed) reads as
// what it means; the rest are already words.
export function runStateLabel(state) {
  return state === "ended_without_consensus" ? "ended without agreement" : state || "idle";
}

export function runActive(snapshot) {
  return !!snapshot?.run && ACTIVE.has(snapshot.run.state);
}

// Whether Start can be pressed now: { ok, reason, forceable }. A button that can only fail is disabled, and says
// why. A down hospital is the one reason the organiser may override (forceable): the server refuses that start
// too unless it is forced, because the run would wait for that hospital and end without agreement (RV-U7).
export function startReadiness(snapshot, connection = "live") {
  if (!snapshot || connection !== "live") return { ok: false, reason: "Waiting for the live connection to the hub." };
  if (runActive(snapshot)) {
    return { ok: false, reason: `Run ${snapshot.run.run_id} is ${snapshot.run.state}: stop it before starting another.` };
  }
  const online = onlineHospitals(snapshot).length;
  if (online < MIN_HOSPITALS) {
    return { ok: false, reason: `Needs ${MIN_HOSPITALS} online hospitals (${online} now).` };
  }
  // checked before the down hospitals: a forced start must not skip it
  const engines = configuredEngines(snapshot);
  if (engines.length > 1) {
    return { ok: false, reason: `The hospitals run different engines (${engines.join(", ")}): give every node the `
      + "same engine: and bits: and restart them." };
  }
  const down = downHospitals(snapshot);
  if (down.length) {
    return { ok: false, forceable: true, reason: `${down.map(name).join(", ")} ${isAre(down)} down: a run would stall at `
      + `${down.length === 1 ? "its" : "their"} neighbours and end without agreement. Wait for `
      + `${down.length === 1 ? "it" : "them"}, remove ${down.length === 1 ? "it" : "them"} on Nodes, or start anyway.` };
  }
  return { ok: true, reason: null };
}

// Whether the Start dialog offers "Start anyway": when the snapshot shows a down hospital (forceable), or when the
// snapshot saw no problem but the server's 409 said a member had just gone stale (force_available). Never past any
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
      + `back${until}. To go on without ${one ? "it" : "them"}, remove ${one ? "it" : "them"} on Nodes; or stop the run.`,
    to: "/app/nodes", cta: "Check the nodes" };
}

// The one thing to do next: { kind, title, body, to? (a page), start? (opens the Start dialog) }.
export function nextAction(snapshot, connection = "live") {
  if (!snapshot) {
    return { kind: "connecting", title: "Connecting to the hub", body: "The live view appears once the hub answers." };
  }
  const run = snapshot.run;
  const round = Math.max(0, ...onlineHospitals(snapshot).map((n) => n.current_round || 0));
  if (run?.waiting && ACTIVE.has(run.state)) return waitingAction(run);
  if (run?.state === "running") {
    return { kind: "running", title: `Training: round ${round} of ${run.total_rounds}`,
      body: `Run ${run.run_id} is training. Watch loss and consensus on the training monitor.`,
      to: "/app/training", cta: "Open the training monitor" };
  }
  if (run?.state === "paused") {
    return { kind: "paused", title: `Run ${run.run_id} is paused`,
      body: `Paused at round ${round} of ${run.total_rounds}. Resume or stop it from the bar above.`,
      to: "/app/training", cta: "Open the training monitor" };
  }
  const registered = (snapshot.nodes || []).length;
  const online = onlineHospitals(snapshot);
  if (registered === 0) {
    return { kind: "invite-first", title: "Invite your first hospital",
      body: "Create a one-time join code and send it to the hospital with the install command. "
        + "Its computer appears here about 5 minutes after the installer starts.",
      to: "/app/join-codes", cta: "Create a join code" };
  }
  const down = downHospitals(snapshot);
  if (down.length) {
    return { kind: "wait", title: "Waiting for hospitals to come back online",
      body: `${down.map(name).join(", ")} ${isAre(down)} down, so a run would stall at `
        + `${down.length === 1 ? "its" : "their"} neighbours. Wait for ${down.length === 1 ? "it" : "them"}, `
        + `or remove ${down.length === 1 ? "it" : "them"} from the chain on Nodes.`,
      to: "/app/nodes", cta: "Check the nodes" };
  }
  if (online.length < MIN_HOSPITALS) {
    return { kind: "invite-more", title: "Invite one more hospital",
      body: `A run needs ${MIN_HOSPITALS} online hospitals; ${online.length ? name(online[0]) : "none"} `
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

// a hospital the chain lists but that never sent a heartbeat has no age to report
const silence = (n) => (n.seconds_since_heartbeat == null ? "has not reported yet"
  : `is down (no heartbeat for ${Math.round(n.seconds_since_heartbeat)} s)`);

// What the organiser should look at: [{ key, text, to }], most serious first.
export function attention(snapshot) {
  if (!snapshot) return [];
  const items = [];
  const run = snapshot.run;
  if (run && ["failed", "stalled"].includes(run.state)) {
    items.push({ key: "run", text: `Run ${run.run_id} ${run.state}.`, to: "/app/audit" });
  }
  if (run?.state === "ended_without_consensus") {
    items.push({ key: "run", text: `Run ${run.run_id} ended without agreement: it used all ${run.total_rounds} rounds `
      + "and the hospitals still hold different models.", to: "/app/training" });
  }
  for (const n of run?.missing || []) {
    items.push({ key: `missing-${n.node_id}`, text: `${name(n)} never took part in run ${run.run_id}.`, to: "/app/training" });
  }
  for (const n of chainHospitals(snapshot)) {
    if (n.status !== "alive") {
      items.push({ key: `down-${n.node_id}`, text: `${name(n)} ${silence(n)}.`,
        to: "/app/nodes" });
    }
  }
  for (const p of snapshot.proofs || []) {
    if (p.status === "rejected") {
      items.push({ key: `proof-${p.node_id}`, text: `${name(p)}'s signed status was refused${p.rejection ? `: ${p.rejection}` : "."}`,
        to: "/app/nodes" });
    }
  }
  const failed = snapshot.comm?.failed_this_round || 0;
  if (runActive(snapshot) && failed > 0) {
    items.push({ key: "failed", text: `${failed} update${failed === 1 ? "" : "s"} failed to arrive in round ${snapshot.comm.round}.`,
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
