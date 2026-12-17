// What the Runs tab makes of the snapshot and the run history (GET /api/runs, server/runs.js): the live run's
// progress and each hospital's status (status only: the hub shows no hospital's scores or model during a run),
// a run waiting for a hospital that stopped answering, how the last run ended in plain words, and the history's
// result tags. Pure functions only: no React, no window, so node --test covers them. Start's own reasons come
// from overview.js (startReadiness), member status words from memberStatus.js.

import { agoText, clockTime, memberStatus, snapshotTime } from "./memberStatus.js";
import { chainHospitals, downHospitals, onlineHospitals } from "./overview.js";

const ACTIVE = new Set(["running", "paused"]);
const name = (n) => n?.display_name || n?.node_id;

// "A", "A and B", "A, B and C"
export function listed(words) {
  return words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}

const itThem = (n) => (n === 1 ? "it" : "them");

// The round the run is on: the furthest round any online hospital reports.
export function runRound(snapshot) {
  return Math.max(0, ...onlineHospitals(snapshot).map((n) => n.current_round || 0));
}

// { round, total, percent } for the live run's progress bar ("Round 186 of up to 400").
export function runProgress(snapshot) {
  const total = snapshot?.run?.total_rounds || 0;
  const round = runRound(snapshot);
  return { round, total, percent: total ? Math.min(100, Math.round((round / total) * 100)) : 0 };
}

// Whom a run in progress is waiting for (snapshot.run.waiting, from the run-wait engine): [{ node_id, display_name }].
export function waitingFor(run) {
  const w = run?.waiting;
  if (!w || !Array.isArray(w.for) || !ACTIVE.has(run.state)) return [];
  return w.for.map((id) => ({ node_id: id, display_name: w.names?.[id] || id }));
}

// The waiting run's notice (design screen B4): { title, body, members }, or null when the run is not waiting.
// It names whom the run waits for and since when, that nothing is lost, when it gives up, and the two ways on.
export function waitingNotice(run) {
  const members = waitingFor(run);
  if (!members.length) return null;
  const w = run.waiting;
  const who = listed(members.map(name));
  const n = members.length;
  const since = w.since != null ? ` since ${clockTime(w.since * 1000)}` : "";
  const limit = w.wait_limit_s != null ? ` It waits up to ${agoText(w.wait_limit_s)} in total` : " It waits";
  const until = w.gives_up_at != null ? `, until ${clockTime(w.gives_up_at * 1000)}` : "";
  return {
    title: `Run ${run.run_id} is waiting for ${who}`,
    body: `Paused at round ${w.round ?? "?"}${since}. Nothing is lost: it continues by itself when ${n === 1 ? "it is" : "they are"} `
      + `back.${limit}${until}, and then ends without an agreed model; every hospital keeps its data and progress. `
      + `To go on without ${itThem(n)}, remove ${itThem(n)} from the network; or stop the run.`,
    members,
  };
}

// One hospital's part in the live run, status only: { tone, label }. Never a score, a loss or a model.
export function hospitalRunStatus(node, run, now = Date.now()) {
  const st = memberStatus(node, now);
  if (waitingFor(run).some((m) => m.node_id === node.node_id)) {
    return { tone: "attention", label: st.state === "online" ? "Not answering" : `Not answering · ${st.label}` };
  }
  if (node.status !== "alive") return { tone: st.tone, label: st.detail ? `${st.label} (${st.detail})` : st.label };
  if (node.run_id !== run?.run_id) return { tone: "idle", label: "Not in this run" };
  if (node.run_state === "paused") return { tone: "waiting", label: "Paused" };
  if (node.run_state === "running") {
    return run.waiting ? { tone: "waiting", label: "Waiting with the others" } : { tone: "active", label: "Training" };
  }
  return { tone: "idle", label: node.run_state || "Idle" };
}

// The chain's hospitals in chain order, each with its status in the live run.
export function liveHospitals(snapshot) {
  const now = snapshotTime(snapshot);
  return chainHospitals(snapshot).map((n) => ({ node_id: n.node_id, display_name: name(n),
    ...hospitalRunStatus(n, snapshot?.run, now) }));
}

// "12.3 KB": bytes in words for a sentence.
export function bytesText(n) {
  if (n == null) return "-";
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${n} bytes`;
}

// How close the hospitals are to agreeing, in words: { measured, text }. An engine without an agreement check
// (the gossip baseline) says so instead of a number.
export function agreementText(snapshot) {
  const c = snapshot?.consensus;
  if (!c?.edges?.length) {
    return /gossip/i.test(snapshot?.run?.engine || snapshot?.engine || "")
      ? { measured: false, text: "This engine does not measure agreement: it runs every round to the limit." }
      : { measured: false, text: "The first measure of agreement appears after the first round." };
  }
  if (c.reached) {
    return { measured: true, text: `The hospitals' models are within the agreement line (round ${c.latest_round}). `
      + "They have agreed once the gap stays under it for 3 rounds in a row." };
  }
  return { measured: true, text: `Not agreed yet: the hospitals' models are still further apart than the agreement `
    + `line (round ${c.latest_round ?? "-"}). They have agreed once the gap stays under it for 3 rounds in a row.` };
}

const timeOf = (iso) => (iso ? clockTime(Date.parse(iso)) : null);
const names = (list) => listed((list || []).map(name));

// The tags a run carries in the history: [{ tone, text }] (Tag tones), how it ended first.
export function historyTags(entry, liveState = null) {
  const tags = [];
  const result = liveState && ACTIVE.has(liveState) ? liveState : entry.result;
  switch (result) {
    case "running":
      tags.push({ tone: "info", text: "In progress" });
      break;
    case "paused":
      tags.push({ tone: "waiting", text: "Paused" });
      break;
    case "agreed":
      tags.push({ tone: "ok", text: entry.converged_round != null ? `Agreed at round ${entry.converged_round}` : "Agreed" });
      break;
    case "completed":
      tags.push({ tone: "neutral", text: `Finished all ${entry.total_rounds} rounds` });
      break;
    case "no-agreement":
      tags.push({ tone: "attention", text: "Ended without agreement" });
      if (entry.reason?.kind === "wait-limit") tags.push({ tone: "attention", text: "Waited too long" });
      break;
    case "stopped":
      tags.push({ tone: "neutral", text: entry.ended_round != null ? `Stopped at round ${entry.ended_round}` : "Stopped" });
      break;
    case "failed":
      tags.push({ tone: "attention", text: "Failed" });
      break;
    default:
      tags.push({ tone: "neutral", text: "No end recorded" });
  }
  if (entry.forced?.past?.length) tags.push({ tone: "waiting", text: `Started without ${names(entry.forced.past)}` });
  if (entry.removed?.length) tags.push({ tone: "neutral", text: `Went on without ${names(entry.removed)} (removed)` });
  return tags;
}

// The snapshot's word for a run that is over, as a history result (server/runs.js).
const RESULT_OF_STATE = { ended_without_consensus: "no-agreement", stopped: "stopped", failed: "failed",
  completed: "completed", stalled: "stalled" };

// How the newest run ended, for the finished-run card: { tone, title, body, next } (Banner tone, plain words; next
// is what to try, or null), or null while it is still going or there is no run. `entry` is that run's history
// entry (GET /api/runs), when it has loaded: it carries the reasons the hospitals recorded, and an end they
// recorded wins over the snapshot's state. (Once every hospital has restarted after a run, none reports being in it
// and the snapshot calls it "stalled", though the hospitals recorded how it really ended.)
export function finishedRun(snapshot, entry = null) {
  const run = snapshot?.run;
  if (!run || ACTIVE.has(run.state)) return null;
  const id = run.run_id;
  const reason = entry?.reason;
  const round = entry?.ended_round;
  const keeps = "Every hospital keeps its data and the progress it made.";
  const missing = run.missing || [];
  const notTaken = missing.length
    ? ` ${names(missing)} never took part, so the model did not learn from ${missing.length === 1 ? "its" : "their"} patients.`
    : "";
  const forced = entry?.forced?.past?.length
    ? ` It was started without ${names(entry.forced.past)}${entry.forced.by ? ` by ${entry.forced.by}` : ""}`
      + `${entry.forced.at ? ` at ${timeOf(entry.forced.at)}` : ""}.`
    : "";
  const removed = entry?.removed?.length ? ` It went on without ${names(entry.removed)} after you removed `
    + `${itThem(entry.removed.length)}.` : "";

  const recorded = entry?.result && entry.result !== "unfinished" ? entry.result : null;
  const outcome = recorded || RESULT_OF_STATE[run.state] || null;

  if (outcome === "no-agreement") {
    if (reason?.kind === "wait-limit") {
      const who = reason.waiting_for?.length ? names(reason.waiting_for) : "a hospital that stopped answering";
      const limit = reason.wait_limit_s != null ? ` within ${agoText(reason.wait_limit_s)}` : " in time";
      return { tone: "attention", title: `Run ${id} ended: ${who} didn't come back${limit}`,
        body: `The run waited${round != null ? ` at round ${round}` : ""} and then ended without an agreed model. `
          + `${keeps}${forced}${removed}${notTaken}`,
        next: `Start again once ${who === "a hospital that stopped answering" ? "every hospital" : who} is online, or `
          + `remove ${reason.waiting_for?.length === 1 ? "it" : "the hospitals that are gone"} from the network first.` };
    }
    return { tone: "attention", title: `Run ${id} ended without agreement`,
      body: `It used all ${run.total_rounds} rounds and the hospitals still hold different models, so there is no `
        + `agreed model. ${keeps}${forced}${removed}${notTaken}`,
      next: forced ? "Start again when every hospital is online." : "Start again when every hospital is online; a run "
        + "with all of them agrees more often." };
  }
  if (outcome === "stopped") {
    const waiting = reason?.while_waiting_for?.length ? ` while it waited for ${names(reason.while_waiting_for)}` : "";
    return { tone: "info", title: `Run ${id} was stopped${round != null ? ` at round ${round}` : ""}`,
      body: `It was stopped${waiting} before the hospitals agreed, so there is no agreed model. ${keeps}${forced}${removed}`,
      next: "Start a new run when you are ready." };
  }
  if (outcome === "failed") {
    return { tone: "attention", title: `Run ${id} failed`,
      body: `A hospital reported an error${reason?.error ? ` (${reason.error})` : ""}, so the run ended. ${keeps} `
        + "The activity log on the Security tab says where it stopped.",
      next: "Start a new run once the hospital is working again." };
  }
  if (outcome === "stalled") {
    return { tone: "attention", title: `Run ${id} stopped making progress`,
      body: `No online hospital is working on it any more, so it ended without an agreed model. ${keeps}`,
      next: "Start a new run when the hospitals are online." };
  }
  if (outcome === "agreed" || outcome === "completed") {
    const at = entry?.converged_round ?? snapshot?.consensus?.converged_round;
    if (outcome === "agreed" || at != null) {
      return { tone: "ok", title: `Run ${id} agreed${at != null ? ` at round ${at}` : ""}`,
        body: `The hospitals agreed on one shared model.${forced}${removed}${notTaken}`, next: null };
    }
    return { tone: "ok", title: `Run ${id} finished all ${run.total_rounds} rounds`,
      body: `This engine does not check for agreement; it ran every round.${forced}${removed}${notTaken}`, next: null };
  }
  return null;
}

// Who a Start anyway goes ahead without: the snapshot's hospitals that are not online, else the ones the server's
// 409 named (it can see a member go quiet before the next snapshot does). [{ node_id, display_name, status }]
export function startAnywayWithout(snapshot, serverStale = []) {
  const now = snapshotTime(snapshot);
  const down = downHospitals(snapshot);
  if (down.length) {
    return down.map((n) => {
      const st = memberStatus(n, now);
      return { node_id: n.node_id, display_name: name(n), status: st.detail ? `${st.label} (${st.detail})` : st.label };
    });
  }
  return serverStale.map((n) => ({ node_id: n.node_id, display_name: name(n), status: null }));
}
