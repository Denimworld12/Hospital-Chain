// node --test: the Security tab's activity log in sentences (activity.js), and the Settings tab's words
// (settingsView.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { activityLog, describe, safetyPause, whenText } from "./activity.js";
import { checkIns } from "./memberStatus.js";
import { durationText, hospitalVersions } from "./settingsView.js";

const names = { "hospital-a": "Harbour General", "hospital-b": "St Mary's", "hospital-c": "Northfield" };
// 12:00 on the test machine's own clock, so the HH:MM reads the same in any timezone
const NOON = new Date(2026, 11, 17, 12, 0, 0).getTime();
const at = (h, m, day = 17) => new Date(2026, 11, day, h, m).toISOString();
const entry = (event, extra = {}) => ({ id: 1, ts: at(10, 52), event, run_id: "run-1", sender: null, receiver: null,
  first_round: null, round: null, times: 1, nodes: ["hospital-a"], detail: {}, ...extra });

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
  assert.equal(activityLog([entry("run_started", { times: 2, detail: { initiated_by: "dashboard" } })], names, NOON)[0].repeat, null);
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
  const invite = describe(dir("join_code_created", { by: "arao", expires_at: at(16, 40) }, "arao"), names, NOON);
  assert.equal(invite.text, "arao created an invite");
  assert.equal(invite.detail, "Expires today 16:40");
  assert.equal(describe(dir("join_code_revoked", { by: "arao" }, "arao"), names).text, "arao cancelled an invite");
  assert.equal(describe(dir("member_removed", { by: "arao" }, "arao"), names).text, "arao removed a hospital from the network");
  assert.equal(describe(entry("node_registered", { nodes: ["hospital-b"], detail: { patients: 398 } }), names).detail,
    "398 usable patient rows on its own computer");
});

test("an event the page has no words for is still shown, by hospital, never dropped", () => {
  const e = describe(entry("run_waiting_for_member", { nodes: ["hospital-b"] }), names);
  assert.equal(e.text, "St Mary's: run waiting for member");
});

test("the safety pause is an alarm only while the run it paused is still paused", () => {
  const eq = entry("membership_equivocation", { run_id: "run-7" });
  assert.equal(describe(eq, names).tag, "alarm");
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
