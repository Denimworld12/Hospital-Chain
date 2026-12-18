// The Security tab's activity log in sentences: one entry from GET /api/activity (server/activity.js: one fact, however
// many hospitals logged it or how often it repeated) becomes "St Mary's Hospital joined with an invite".
// Pure functions only: no React, no window, so node --test covers them.

import { clockTime } from "./memberStatus.js";

// tag: "check" marks something a person should look at (a refused update, a forced start); "alarm" is training
// paused for safety. Everything else is the network's ordinary life.
const CHECK = "check";
const ALARM = "alarm";

// What a safety pause may mean: the Security tab's banner and the log entry say it in the same words.
export const SAFETY_PAUSE_MEANING = "This can mean the member list was changed without your knowledge. Training stays " +
  "paused until every hospital reports the same list.";

const list = (names) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`);
const plural = (n, one, many) => (n === 1 ? one : many);

// "Run 12 rounds" detail lines and repeat counts.
function rounds(e) {
  if (e.first_round != null && e.round != null && e.first_round !== e.round) return `rounds ${e.first_round} to ${e.round}`;
  return e.round != null ? `round ${e.round}` : null;
}

// What the person who did something is called. The dashboard starts runs as "dashboard": the organiser, from here.
function person(who) {
  if (!who || who === "dashboard" || who === "dashboard (forced)") return null;
  return who;
}

// A sentence for one entry: { text, who, tag, detail }. names maps node ids to hospital names.
export function describe(e, names = {}, now = Date.now()) {
  const name = (id) => (id === "directory" ? "the hub" : names[id] || id || "a hospital");
  const d = e.detail || {};
  const node = name(e.nodes?.length === 1 ? e.nodes[0] : e.receiver || e.sender);
  const where = rounds(e);
  switch (e.event) {
    case "run_started": {
      const by = person(d.initiated_by);
      // a forced start has its own entry, with who forced it past whom (run_start_forced)
      const text = by ? `${by} started a run` : d.initiated_by === "dashboard (forced)"
        ? "A run started on the hospitals that were online" : "A run was started from this console";
      return { text, who: by || "Organiser", detail: d.rounds ? `Up to ${d.rounds} rounds` : null };
    }
    case "run_start_forced": {
      const stale = (d.stale || []).map((m) => m.display_name || name(m.node_id));
      const verb = plural(stale.length, "was", "were");
      return { text: `${d.forced_by || "The organiser"} started a run while ${list(stale) || "a hospital"} ${verb} offline`,
        who: d.forced_by || "Organiser", tag: CHECK, detail: "Started anyway, past the offline check" };
    }
    case "run_paused":
      return { text: `The run was paused${where ? ` at ${where}` : ""}`, who: "Network" };
    case "run_resumed":
      return { text: `The run was resumed${where ? ` at ${where}` : ""}`, who: "Network" };
    case "run_stopped":
      return { text: `The run was stopped${where ? ` at ${where}` : ""}`, who: "Network" };
    case "run_completed":
      return { text: `The run finished${where ? ` at ${where}` : ""}`, who: "Network" };
    case "run_failed":
      return { text: `The run stopped with an error on ${node}`, who: node, tag: CHECK, detail: d.error || null };
    case "consensus_detected":
      return { text: `The hospitals agreed on one model at round ${d.converged_round ?? e.round}`, who: "Network" };
    case "membership_changed":
      return { text: "The member list changed", who: "Network",
        detail: Array.isArray(d.chain) ? `Training order: ${d.chain.map(name).join(", ")}` : null };
    case "membership_equivocation":
      return { text: "Training paused for safety: hospitals received different versions of the member list",
        who: "Network", tag: ALARM,
        detail: SAFETY_PAUSE_MEANING };
    case "membership_late":
    case "membership_rejected":
      return { text: `${node} refused a member list it could not trust`, who: node, tag: CHECK, detail: d.reason || null };
    case "node_registered":
      return { text: `${node} connected to the hub`, who: node,
        detail: d.patients != null ? `${d.patients} usable patient rows on its own computer` : null };
    case "joined_run":
      return { text: `${node} joined the run${where ? ` at ${where}` : ""}`, who: node };
    case "left_chain":
      return { text: `${node} left the training order`, who: node };
    case "leave_requested":
      return { text: `${node} asked to leave the network`, who: node };
    case "left_stays_out":
      return { text: `${node} restarted and stayed out, because it had left the network`, who: node };
    case "leave_refused":
      return { text: `${node} refused a request to take it out of the network from a caller that is not allowed to`,
        who: node, tag: CHECK };
    case "rejoined_network":
    case "rejoined":
      return { text: `${node} came back to the network`, who: node };
    // a neighbour's row names the rejoiner as sender; the rejoiner's own row (the hub unreachable at its restart,
    // node/main.py rejoin_from_saved) has no sender: it is the row's own hospital
    case "rejoin_accepted":
      if (!e.sender) return { text: `${node} came back using its saved member list while the hub was unreachable`, who: node };
      return { text: `${name(e.receiver)} let ${name(e.sender)} back into the run`, who: name(e.sender) };
    case "rejoin_refused":
      if (!e.sender) {
        return { text: `${node} tried to come back while the hub was unreachable and its neighbours refused`, who: node,
          tag: CHECK, detail: d.reason || null };
      }
      return { text: `${name(e.sender)} tried to come back and was refused`, who: name(e.sender), tag: CHECK,
        detail: d.reason || null };
    case "rejoin_unusable":
      return { text: `${node} restarted while the hub was unreachable and could not use its saved member list`,
        who: node, tag: CHECK, detail: d.reason || null };
    case "stop_accepted":
      // round: where they agreed; stop_at: the round the run stops at
      return { text: `The hospitals agreed${e.round != null ? ` at round ${e.round}` : ""} to stop the run${
        d.stop_at != null ? ` at round ${d.stop_at}` : ""}`, who: "Network" };
    case "run_ended_without_consensus": {
      // every hospital logs it: at its round limit, or (PR 52's run-wait) when it waited too long for a member
      const waitedFor = d.ended === "wait limit" ? (d.waiting_for || []).map(name) : [];
      const after = d.ended !== "wait limit" ? "" : ` after waiting too long for ${list(waitedFor) || "a hospital"}`;
      return { text: `The run ended without the hospitals agreeing${e.round != null ? `, at round ${e.round}` : ""}${after}`,
        who: "Network" };
    }
    case "rejoined_run":
      return { text: `${node} restarted and rejoined the run${where ? ` at ${where}` : ""} with a fresh model`, who: node };
    case "run_waiting": {
      const waitingFor = (d.for || []).map((id) => d.names?.[id] || name(id));
      return { text: `The run is waiting for ${list(waitingFor) || "a hospital"}${where ? ` at ${where}` : ""}`,
        who: "Network",
        detail: "It goes on by itself when they are back, and ends without agreement if the wait runs out" };
    }
    case "run_wait_ended": {
      const waited = (d.waited_for || []).map(name);
      const verb = d.outcome === "removed" ? "went on without" : "stopped waiting for";
      return { text: `The run ${verb} ${list(waited) || "a hospital"}${where ? ` at ${where}` : ""}`, who: "Network",
        detail: d.how || null };
    }
    case "snapshot_rejected":
      return { text: `${name(e.receiver)} refused a catch-up copy from ${name(e.sender)}`, who: name(e.sender),
        tag: CHECK, detail: d.reason || null };
    case "round_rolled_back":
      return { text: `${node} threw away a bad training step${where ? ` at ${where}` : ""} and kept its previous model`,
        who: node, detail: null };
    case "checkpoint_not_resumed":
      return { text: `${node} restarted and could not continue from its saved progress`, who: node,
        detail: d.reason || null };
    case "rejoined_from_checkpoint":
      return { text: `${node} restarted and rejoined the run from its saved progress${where ? ` at ${where}` : ""}`,
        who: node };
    case "model_released":
      return { text: `${node} released its final model of the run`, who: node };
    case "update_received":
      return { text: `${name(e.receiver)} refused an update from ${name(e.sender)}: it was changed on the way`,
        who: name(e.sender), tag: CHECK };
    case "update_rejected":
      return { text: `${name(e.receiver)} refused an update from ${name(e.sender)}`, who: name(e.sender), tag: CHECK,
        detail: d.reason || d.status || null };
    case "neighbour_unreachable":
      return { text: `${name(e.sender)} could not reach ${name(e.receiver)}`, who: name(e.sender) };
    case "round_degraded":
      return { text: `${node} trained without a fresh update from ${list((d.missing || []).map(name)) || "a neighbour"}`,
        who: node };
    case "tls_pin_mismatch":
      return { text: e.receiver === "directory" ? `${name(e.nodes?.[0])} found the hub's identity changed and refused to connect`
        : `${name(e.nodes?.[0])} refused a connection from ${name(e.sender || e.receiver)}: its certificate did not match`,
      who: name(e.nodes?.[0]), tag: CHECK };
    case "call_refused":
      return { text: `${node} refused a request it does not accept from that caller`, who: node, tag: CHECK,
        detail: d.reason || null };
    case "proof_rejected":
      return { text: `A signed check-in from ${name(e.sender)} was refused`, who: name(e.sender), tag: CHECK,
        detail: d.reason || null };
    case "enrolled":
      return { text: `${d.display_name || name(e.sender)} joined with an invite`, who: d.display_name || name(e.sender) };
    case "enroll_rejected":
      return { text: `Someone tried to join${d.display_name ? ` as ${d.display_name}` : ""} and was refused`, who: "Hub",
        tag: CHECK, detail: d.reason || null };
    case "join_code_created":
      return { text: `${d.by || "The organiser"} created an invite`, who: d.by || "Organiser",
        // the directory writes expires_at in epoch seconds (directory/app.py), as network.js reads it
        detail: d.expires_at ? `Expires ${whenText(typeof d.expires_at === "number" ? d.expires_at * 1000 : d.expires_at, now).replace(/^[A-Z]/, (c) => c.toLowerCase())}` : null };
    case "join_code_revoked":
      return { text: `${d.by || "The organiser"} cancelled an invite`, who: d.by || "Organiser" };
    case "member_removed":
      return { text: `${d.by || "The organiser"} removed ${name(d.node_id)} from the network`, who: d.by || "Organiser" };
    case "leave_relayed":
      return { text: `${d.by || "The organiser"} asked ${name(d.node_id)} to leave the network`, who: d.by || "Organiser" };
    default:
      // an event this page has no words for yet: still shown, never hidden
      return { text: `${node}: ${String(e.event || "event").replaceAll("_", " ")}`, who: node };
  }
}

// "Today 10:52", "Yesterday 18:03" or "14 Dec 10:40", on the organiser's own clock.
export function whenText(ts, now = Date.now()) {
  const t = new Date(ts);
  if (Number.isNaN(t.getTime())) return "";
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((day(new Date(now)) - day(t)) / 86400000);
  const clock = clockTime(t.getTime());
  if (days === 0) return `Today ${clock}`;
  if (days === 1) return `Yesterday ${clock}`;
  const month = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][t.getMonth()];
  return `${t.getDate()} ${month}${t.getFullYear() !== new Date(now).getFullYear() ? ` ${t.getFullYear()}` : ""} ${clock}`;
}

// The page's rows: { id, when, text, who, tag, detail, repeat }, newest first. repeat says how often a repeating
// entry happened, from the server's network flag ("12 times, rounds 4 to 19"), null for a one-off.
export function activityLog(entries, names = {}, now = Date.now()) {
  return (entries || []).map((e) => {
    const s = describe(e, names, now);
    const span = rounds(e);
    const repeat = e.times > 1 && !e.network
      ? `${e.times} times${span && span.startsWith("rounds") ? `, ${span}` : ""}` : null;
    return { id: e.id, when: whenText(e.ts, now), ts: e.ts, text: s.text, who: s.who, tag: s.tag || null,
      detail: s.detail || null, repeat, run: e.run_id || null };
  });
}

// The safety-pause alarm to show at the top of the page: the newest "different member lists" entry of the run that is
// paused right now, or null.
export function safetyPause(entries, run) {
  if (!run || run.state !== "paused") return null;
  return (entries || []).find((e) => e.event === "membership_equivocation" && e.run_id === run.run_id) || null;
}
