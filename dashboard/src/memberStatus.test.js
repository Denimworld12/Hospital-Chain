// node --test: a hospital's status in words (src/memberStatus.js): Online, Reconnecting for the first minute,
// Offline since HH:MM after it, and signed check-ins "None since HH:MM".

import { test } from "node:test";
import assert from "node:assert/strict";
import { agoText, checkInStatus, clockTime, memberStatus, shortStatus, snapshotTime, statusText } from "./memberStatus.js";

// 12:00 on the test machine's own clock, so the HH:MM reads the same in any timezone
const NOON = new Date(2026, 11, 17, 12, 0, 0).getTime();
const down = (s) => ({ node_id: "h", status: "down", seconds_since_heartbeat: s });

test("a member with a fresh heartbeat is Online", () => {
  const st = memberStatus({ status: "alive", seconds_since_heartbeat: 2 }, NOON);
  assert.deepEqual([st.state, st.tone, st.label, st.detail], ["online", "ok", "Online", null]);
  assert.equal(statusText(st), "Online");
});

test("from 7 to 60 seconds of silence a member is Reconnecting, with how long", () => {
  for (const s of [7.5, 23, 60]) {
    const st = memberStatus(down(s), NOON);
    assert.equal(st.state, "reconnecting", `${s} s`);
    assert.equal(st.tone, "waiting");
    assert.equal(st.label, "Reconnecting");
  }
  assert.equal(statusText(memberStatus(down(23), NOON)), "Reconnecting (23 s)");
  assert.equal(memberStatus(down(23), NOON).sentence, "is reconnecting (connection lost 23 s ago)");
});

test("after a minute a member is Offline since the time it went quiet, and how long ago", () => {
  const st = memberStatus(down(3 * 3600), NOON);
  assert.deepEqual([st.state, st.tone, st.label, st.detail], ["offline", "attention", "Offline since 09:00", "3 h ago"]);
  assert.equal(statusText(st), "Offline since 09:00 (3 h ago)");
  assert.equal(st.sentence, "has been offline since 09:00 (3 h ago)");
  assert.equal(memberStatus(down(61), NOON).label, "Offline since 11:58");
});

test("a member never heard from has joined but not connected yet (no made-up time)", () => {
  const st = memberStatus({ node_id: "h", status: "down", seconds_since_heartbeat: null }, NOON);
  assert.deepEqual([st.state, st.label, st.detail], ["not-connected", "Joined, not connected yet", null]);
  assert.equal(memberStatus({ node_id: "h" }, NOON).state, "not-connected");
});

test("durations and clock times read plainly", () => {
  assert.equal(agoText(12.4), "12 s");
  assert.equal(agoText(240), "4 min");
  assert.equal(agoText(3 * 3600 + 100), "3 h");
  assert.equal(agoText(3 * 86400), "3 days");
  assert.equal(clockTime(new Date(2026, 0, 1, 9, 5).getTime()), "09:05");
  assert.equal(clockTime(new Date(2026, 0, 1, 23, 59).getTime()), "23:59");
});

test("the snapshot's own time is what silence counts back from", () => {
  assert.equal(snapshotTime({ generated_at: new Date(NOON).toISOString() }), NOON);
  const before = Date.now();
  assert.ok(snapshotTime({}) >= before, "without one, now");
});

test("signed check-ins: verified, refused, none since HH:MM, none yet", () => {
  assert.equal(checkInStatus({ status: "verified" }, NOON).label, "Signature verified");
  assert.equal(checkInStatus({ status: "rejected" }, NOON).label, "Refused");
  assert.equal(checkInStatus({ status: "stale", seconds_since_proof: 2 * 3600 }, NOON).label, "None since 10:00");
  assert.equal(checkInStatus({ status: "none" }, NOON).label, "None yet");
  assert.equal(checkInStatus(undefined, NOON).label, "None yet");
});

test("a negative age (the hub's clock stepped back) reads as 0 s, never as a negative time", () => {
  assert.equal(agoText(-3), "0 s");
});

test("over a day reads in hours until two days, then in days", () => {
  assert.equal(agoText(86400), "24 h");
  assert.equal(agoText(2 * 86400), "2 days");
});

test("a quiet check-in with no age reads none recently, not a made-up time", () => {
  assert.equal(checkInStatus({ status: "stale", seconds_since_proof: null }, NOON).label, "None recently");
});

test("the map's short status: never 'down', and no time for a member that never reported", () => {
  assert.equal(shortStatus(memberStatus({ status: "alive" }, NOON)), "Online");
  assert.equal(shortStatus(memberStatus(down(8), NOON)), "Reconnecting 8 s");
  assert.equal(shortStatus(memberStatus(down(3 * 3600), NOON)), "Offline since 09:00");
  assert.equal(shortStatus(memberStatus(down(null), NOON)), "Not connected yet");
});
