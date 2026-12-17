// node --test: the Security tab's activity query and raw-log download (server/activity.js), and the Settings tab's
// facts (server/settings.js). No Postgres: the query is checked for what it leaves out and how it groups, with a
// pool that records what it was asked.

import { test } from "node:test";
import assert from "node:assert/strict";
import { ACTIVITY_SQL, activityRows, logCsv, NETWORK_EVENTS, REPEATING_EVENTS, ROUTINE_EVENTS } from "./activity.js";
import { DEFAULTS, hubSettings } from "./settings.js";

test("activity leaves routine traffic out, keeps a tampered update, and groups one fact into one entry", async () => {
  const asked = [];
  const pool = { query: async (sql, params) => {
    asked.push({ sql, params });
    return { rows: [{ id: "42", event: "run_started" }] };
  } };
  assert.deepEqual(await activityRows(pool), [{ id: 42, event: "run_started" }]);
  const [{ sql, params }] = asked;
  assert.equal(sql, ACTIVITY_SQL);
  assert.deepEqual(params, [ROUTINE_EVENTS, NETWORK_EVENTS, REPEATING_EVENTS, 60]);
  assert.ok(ROUTINE_EVENTS.includes("snapshot_served"));
  // every verified update is routine; one whose checksum did not match is not
  assert.match(sql, /NOT \(event = 'update_received' AND COALESCE\(detail->>'verified', 'true'\) <> 'false'\)/);
  // a run start every hospital logged is one fact; a refusal repeated every round is one entry with its count
  assert.ok(NETWORK_EVENTS.includes("run_started") && NETWORK_EVENTS.includes("run_start_forced"));
  assert.ok(REPEATING_EVENTS.includes("neighbour_unreachable") && REPEATING_EVENTS.includes("proof_rejected"));
  assert.match(sql, /COUNT\(\*\)::int AS times/);
  assert.match(sql, /ORDER BY MAX\(id\) DESC/);
});

test("the raw log downloads as CSV a spreadsheet opens safely", () => {
  const csv = logCsv([
    { id: 2, ts: new Date("2026-12-17T10:52:00Z"), node_id: "hospital-a", event: "update_rejected", run_id: "run-1",
      round: 4, sender: "=HYPERLINK(\"x\")", receiver: "hospital-a", payload_bytes: null, checksum: null,
      detail: { reason: "bad, \"signature\"" } },
  ]);
  const [head, row, end] = csv.split("\r\n");
  assert.equal(head, "id,ts,node_id,event,run_id,round,sender,receiver,payload_bytes,checksum,detail");
  assert.equal(row, '2,2026-12-17T10:52:00.000Z,hospital-a,update_rejected,run-1,4,"\'=HYPERLINK(""x"")",'
    + 'hospital-a,,,"{""reason"":""bad, \\""signature\\""""}"');
  assert.equal(end, "");
});

test("settings are the hub's own, as installed, with the code's defaults when unset", () => {
  assert.deepEqual(hubSettings({}), {
    hub_address: null, installer_version: DEFAULTS.installer_version, offline_after_s: 7, check_in_window_s: 35,
    session_hours: 12, admin_user: "admin",
  });
  assert.deepEqual(hubSettings({ HUB_ADDRESS: "100.64.0.1", HUB_DIRECTORY_PORT: "9100", INSTALLER_VERSION: "v1.2.0",
    HEARTBEAT_STALE_S: "15", PROOF_STALE_S: "40", SESSION_HOURS: "8", DASHBOARD_ADMIN_USER: "arao" }), {
    hub_address: "100.64.0.1:9100", installer_version: "v1.2.0", offline_after_s: 15, check_in_window_s: 40,
    session_hours: 8, admin_user: "arao",
  });
  // nonsense is not shown as a setting
  assert.equal(hubSettings({ HEARTBEAT_STALE_S: "soon" }).offline_after_s, 7);
  assert.equal(hubSettings({ HUB_ADDRESS: "hub.example", HUB_DIRECTORY_PORT: "-1" }).hub_address, "hub.example:8100");
});
