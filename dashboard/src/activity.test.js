// node --test: the Security tab's activity log in sentences (activity.js), and the Settings tab's words
// (settingsView.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { activityLog, describe, SAFETY_PAUSE_MEANING, safetyPause, whenText } from "./activity.js";
import { checkIns } from "./memberStatus.js";
import { durationText, hospitalVersions } from "./settingsView.js";

const names = { "hospital-a": "Harbour General", "hospital-b": "St Mary's", "hospital-c": "Northfield" };
// 12:00 on the test machine's own clock, so the HH:MM reads the same in any timezone
const NOON = new Date(2026, 11, 17, 12, 0, 0).getTime();
const at = (h, m, day = 17) => new Date(2026, 11, day, h, m).toISOString();
const entry = (event, extra = {}) => ({ id: 1, ts: at(10, 52), event, run_id: "run-1", sender: null, receiver: null,
  first_round: null, round: null, times: 1, network: false, nodes: ["hospital-a"], detail: {}, ...extra });

test("runs read as sentences, once for the network, never as raw event names", () => {
  const started = describe(entry("run_started", { nodes: ["hospital-a", "hospital-b"], times: 2,
    detail: { initiated_by: "dashboard", rounds: 400 } }), names);
  assert.equal(started.text, "A run was started from this console");
  assert.equal(started.detail, "Up to 400 rounds");
  assert.equal(describe(entry("run_started", { detail: { initiated_by: "dashboard (forced)" } }), names).text,
    "A run started on the hospitals that were online");
  assert.equal(describe(entry("run_paused", { round: 186, first_round: 186 }), names).text, "The run was paused at round 186");
  assert.equal(describe(entry("consensus_detected", { round: 214, detail: { converged_round: 212 } }), names).text,
    "The hospitals agreed on one model at round 212");
  // a start every hospital logged is one entry, not "2 times"
  assert.equal(activityLog([entry("run_started", { times: 2, network: true, detail: { initiated_by: "dashboard" } })], names, NOON)[0].repeat, null);
});

test("a forced start names who forced it and who was offline, and is tagged for a check", () => {
  const forced = describe(entry("run_start_forced", { detail: { forced_by: "arao",
    stale: [{ node_id: "hospital-b", display_name: "St Mary's Hospital" }, { node_id: "hospital-c" }] } }), names);
  assert.equal(forced.text, "arao started a run while St Mary's Hospital and Northfield were offline");
  assert.equal(forced.who, "arao");
  assert.equal(forced.tag, "check");
});

test("refusals are tagged Check and say who refused whom; repeats are counted with their rounds", () => {
  const [row] = activityLog([entry("update_rejected", { sender: "hospital-b", receiver: "hospital-a", times: 12,
    first_round: 4, round: 19, detail: { reason: "bad signature" } })], names, NOON);
  assert.equal(row.text, "Harbour General refused an update from St Mary's");
  assert.equal(row.tag, "check");
  assert.equal(row.detail, "bad signature");
  assert.equal(row.repeat, "12 times, rounds 4 to 19");
  const proof = describe(entry("proof_rejected", { nodes: ["hospital-c"], sender: "hospital-c",
    detail: { reason: "unknown key" } }), names);
  assert.equal(proof.text, "A signed check-in from Northfield was refused");
  assert.equal(proof.tag, "check");
  const changed = describe(entry("update_received", { sender: "hospital-b", receiver: "hospital-a",
    detail: { verified: false } }), names);
  assert.equal(changed.text, "Harbour General refused an update from St Mary's: it was changed on the way");
});

test("joins, invites and removals by the hub read as sentences with the person who did them", () => {
  const dir = (event, detail, sender) => entry(event, { nodes: ["directory"], sender, run_id: null, detail });
  assert.equal(describe(dir("enrolled", { display_name: "Riverside Hospital" }, "hospital-d"), names).text,
    "Riverside Hospital joined with an invite");
  // the directory sends expires_at in epoch seconds (directory/app.py), not milliseconds
  const expires = new Date(2026, 11, 17, 16, 40).getTime() / 1000;
  const invite = describe(dir("join_code_created", { by: "arao", expires_at: expires }, "arao"), names, NOON);
  assert.equal(invite.text, "arao created an invite");
  assert.equal(invite.detail, "Expires today 16:40");
  assert.equal(describe(dir("join_code_revoked", { by: "arao" }, "arao"), names).text, "arao cancelled an invite");
  assert.equal(describe(dir("member_removed", { by: "arao", node_id: "hospital-b" }, "arao"), names).text, "arao removed St Mary's from the network");
  assert.equal(describe(dir("leave_relayed", { by: "arao", node_id: "hospital-b" }, "arao"), names).text, "arao asked St Mary's to leave the network");
  assert.equal(describe(entry("node_registered", { nodes: ["hospital-b"], detail: { patients: 398 } }), names).detail,
    "398 usable patient rows on its own computer");
});

test("every training event a hospital logs reads as a sentence; a refused catch-up copy is a Check", () => {
  const read = (event, extra) => describe(entry(event, extra), names);
  const refused = read("snapshot_rejected", { sender: "hospital-b", receiver: "hospital-a", times: 3,
    detail: { reason: "bad signature" } });
  assert.deepEqual([refused.text, refused.tag, refused.detail],
    ["Harbour General refused a catch-up copy from St Mary's", "check", "bad signature"]);
  const stop = read("stop_accepted", { network: true, nodes: ["hospital-a", "hospital-b"], times: 2, round: 212, first_round: 212,
    detail: { stop_at: 214 } });
  // the round they agreed at, then the round the run stops at
  assert.deepEqual([stop.text, stop.who, stop.detail ?? null], ["The hospitals agreed at round 212 to stop the run at round 214",
    "Network", null]);
  assert.equal(read("round_rolled_back", { round: 40, first_round: 40 }).text,
    "Harbour General threw away a bad training step at round 40 and kept its previous model");
  const notResumed = read("checkpoint_not_resumed", { detail: { reason: "no neighbour is still in this run" } });
  assert.deepEqual([notResumed.text, notResumed.detail],
    ["Harbour General restarted and could not continue from its saved progress", "no neighbour is still in this run"]);
  assert.equal(read("rejoined_from_checkpoint", { round: 88, first_round: 88 }).text,
    "Harbour General restarted and rejoined the run from its saved progress at round 88");
  // PR 52's run-wait rows
  assert.equal(read("run_waiting", { round: 30, first_round: 30, detail: { for: ["hospital-c"], names: { "hospital-c": "Northfield Clinic" } } }).text,
    "The run is waiting for Northfield Clinic at round 30");
  assert.equal(read("run_wait_ended", { round: 31, first_round: 31, detail: { waited_for: ["hospital-c"], outcome: "ended" } }).text,
    "The run stopped waiting for Northfield at round 31");
  assert.equal(read("run_wait_ended", { detail: { waited_for: ["hospital-c"], outcome: "removed" } }).text,
    "The run went on without Northfield");
  // a run that ran out of rounds, or (PR 52) out of patience for a member, without agreeing
  const ended = read("run_ended_without_consensus", { network: true, nodes: ["hospital-a", "hospital-c"], times: 2,
    round: 40, first_round: 40, detail: { ended: "round limit", converged: false } });
  assert.deepEqual([ended.text, ended.who], ["The run ended without the hospitals agreeing, at round 40", "Network"]);
  assert.equal(read("run_ended_without_consensus", { round: 31, first_round: 31,
    detail: { ended: "wait limit", waiting_for: ["hospital-b", "hospital-c"] } }).text,
  "The run ended without the hospitals agreeing, at round 31 after waiting too long for St Mary's and Northfield");
  // PR 52: a gossip hospital that restarted mid-run comes back with a fresh model
  assert.equal(read("rejoined_run", { round: 17, first_round: 17, detail: { rejoin_round: 17 } }).text,
    "Harbour General restarted and rejoined the run at round 17 with a fresh model");
  const network = ["stop_accepted", "run_waiting", "run_wait_ended", "run_ended_without_consensus"];
  const log = activityLog(["snapshot_rejected", "stop_accepted", "round_rolled_back", "checkpoint_not_resumed",
    "rejoined_from_checkpoint", "run_waiting", "run_wait_ended", "run_ended_without_consensus", "rejoined_run"]
    .map((ev) => entry(ev, { times: 2, network: network.includes(ev) })), names, NOON);
  for (const row of log) assert.doesNotMatch(row.text, /_|: [a-z]+ [a-z]+$/, row.text);
  // a stop every hospital accepted is one fact, not "2 times"; a repeated refusal is counted
  assert.equal(log.find((r) => r.text.startsWith("The hospitals agreed")).repeat, null);
  assert.equal(log.find((r) => r.text.startsWith("The run ended without")).repeat, null);
  assert.equal(log[0].repeat, "2 times");
});

test("a hospital that came back while the hub was unreachable reads as a sentence from its own row", () => {
  // node/main.py rejoin_from_saved: the rejoiner logs it, with no sender or receiver
  const own = (event, detail = {}) => describe(entry(event, { nodes: ["hospital-b"], detail }), names);
  const unusable = own("rejoin_unusable", { reason: "my saved member list is not signed by the directory" });
  assert.deepEqual([unusable.text, unusable.who, unusable.tag, unusable.detail],
    ["St Mary's restarted while the hub was unreachable and could not use its saved member list", "St Mary's", "check",
      "my saved member list is not signed by the directory"]);
  assert.equal(own("rejoin_accepted").text,
    "St Mary's came back using its saved member list while the hub was unreachable");
  const refused = own("rejoin_refused", { reason: "the chain changed" });
  assert.deepEqual([refused.text, refused.tag], ["St Mary's tried to come back while the hub was unreachable and its neighbours refused", "check"]);
  // a neighbour's row still names who let whom back
  assert.equal(describe(entry("rejoin_accepted", { sender: "hospital-b", receiver: "hospital-a" }), names).text,
    "Harbour General let St Mary's back into the run");
});

test("an event the page has no words for is still shown, by hospital, never dropped", () => {
  const e = describe(entry("run_waiting_for_member", { nodes: ["hospital-b"] }), names);
  assert.equal(e.text, "St Mary's: run waiting for member");
});

test("the safety pause is an alarm only while the run it paused is still paused", () => {
  const eq = entry("membership_equivocation", { run_id: "run-7" });
  assert.equal(describe(eq, names).tag, "alarm");
  assert.equal(describe(eq, names).detail, SAFETY_PAUSE_MEANING);
  assert.match(SAFETY_PAUSE_MEANING, /the member list was changed without your knowledge/);
  assert.equal(safetyPause([eq], { run_id: "run-7", state: "paused" }), eq);
  assert.equal(safetyPause([eq], { run_id: "run-7", state: "running" }), null);
  assert.equal(safetyPause([eq], { run_id: "run-8", state: "paused" }), null);
  assert.equal(safetyPause([eq], null), null);
});

test("times read Today / Yesterday / a date, on the organiser's clock", () => {
  assert.equal(whenText(at(10, 52), NOON), "Today 10:52");
  assert.equal(whenText(at(18, 3, 16), NOON), "Yesterday 18:03");
  assert.equal(whenText(at(10, 40, 14), NOON), "14 Dec 10:40");
  assert.equal(whenText(new Date(2025, 0, 3, 9, 5).toISOString(), NOON), "3 Jan 2025 09:05");
  assert.equal(whenText("not a time", NOON), "");
});

test("check-ins list every member of the training order, and only live outsiders", () => {
  const snapshot = {
    topology: { chain: ["hospital-a", "hospital-b"] },
    nodes: [{ node_id: "hospital-a", display_name: "Harbour General" }, { node_id: "hospital-b", display_name: "St Mary's" }],
    proofs: [
      { node_id: "hospital-a", display_name: "hospital-a", status: "verified", message: { image_version: "v1.1.0" } },
      { node_id: "hospital-x", display_name: "Removed Clinic", status: "stale", message: { image_version: "v1.0.0" } },
      { node_id: "hospital-d", display_name: "Riverside", status: "verified", message: { image_version: "v1.2.0" } },
    ],
  };
  assert.deepEqual(checkIns(snapshot).map((p) => [p.node_id, p.display_name, p.status]), [
    ["hospital-a", "Harbour General", "verified"], ["hospital-b", "St Mary's", "none"], ["hospital-d", "Riverside", "verified"]]);
  assert.deepEqual(hospitalVersions(snapshot), [
    { version: "v1.1.0", names: ["Harbour General"] }, { version: "v1.2.0", names: ["Riverside"] }]);
  assert.deepEqual(checkIns(null), []);
});

test("setting lengths read in words", () => {
  assert.equal(durationText(7), "7 seconds");
  assert.equal(durationText(1), "1 second");
  assert.equal(durationText(15 * 60), "15 minutes");
  assert.equal(durationText(240 * 60), "4 hours");
  assert.equal(durationText(12 * 3600), "12 hours");
  assert.equal(durationText(90 * 60), "1 hour 30 minutes");
  assert.equal(durationText(30 * 3600), "1 day 6 hours");
  assert.equal(durationText(2 * 86400), "2 days");
});
