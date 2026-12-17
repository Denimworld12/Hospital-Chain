// node --test: the Security and Settings tabs (pages/Security.jsx, pages/Settings.jsx), rendered for real through
// Vite's SSR loader (the project's own JSX transform and aliases), and the hub's console no longer carrying the risk
// assessment page.

import { after, before, describe, test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let SecurityView;
let SettingsView;

before(async () => {
  server = await createServer({
    configFile: new URL("../vite.config.js", import.meta.url).pathname,
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  ({ SecurityView } = await server.ssrLoadModule("/src/pages/Security.jsx"));
  ({ SettingsView } = await server.ssrLoadModule("/src/pages/Settings.jsx"));
});

after(() => server?.close());

const text = (markup) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&quot;/g, '"')
  .replace(/\s+/g, " ").trim();
const NOON = new Date(2026, 11, 17, 12, 0, 0);
const at = (h, m) => new Date(2026, 11, 17, h, m).toISOString();
const snapshot = {
  generated_at: NOON.toISOString(),
  run: { run_id: "run-7", state: "paused" },
  topology: { chain: ["hospital-a", "hospital-b"] },
  nodes: [{ node_id: "hospital-a", display_name: "Harbour General" }, { node_id: "hospital-b", display_name: "St Mary's" }],
  proofs: [
    { node_id: "hospital-a", status: "verified", seconds_since_proof: 3, key_fingerprint: "SHA256:4f9a1c77e2",
      message: { image_version: "v1.1.0", data_rows: 412 } },
    { node_id: "hospital-b", status: "stale", seconds_since_proof: 3 * 3600, message: { image_version: "v1.1.0" } },
  ],
};
const entries = [
  { id: 9, ts: at(10, 52), event: "membership_equivocation", run_id: "run-7", nodes: ["hospital-a"], times: 2, detail: {} },
  { id: 8, ts: at(10, 2), event: "run_start_forced", run_id: "run-7", nodes: ["hospital-a"], times: 1,
    detail: { forced_by: "arao", stale: [{ node_id: "hospital-b" }] } },
  { id: 7, ts: at(9, 40), event: "enrolled", run_id: null, nodes: ["directory"], sender: "hospital-b", times: 1,
    detail: { display_name: "St Mary's" } },
];
const security = (activity, snap = snapshot) => renderToStaticMarkup(createElement(SecurityView,
  { snapshot: snap, activity, now: NOON.getTime() }));

describe("the Security tab", () => {
  test("the activity log is written in sentences, checks tagged, with who did it", () => {
    const out = security({ status: "ready", entries });
    const log = text(out.match(/<ol class="activity".*?<\/ol>/s)[0]);
    assert.match(log, /Today 10:02 arao started a run while St Mary's was offline Check .* arao/);
    assert.match(log, /Today 09:40 St Mary's joined with an invite/);
    assert.doesNotMatch(log, /run_start_forced|enrolled|membership_equivocation/, "no raw event names");
    assert.equal([...out.matchAll(/data-tag="check"/g)].length, 1);
  });

  test("a safety pause of the paused run is an alarm at the top", () => {
    const out = security({ status: "ready", entries });
    assert.match(out, /role="alert"[^>]*data-testid="safety-pause"|data-testid="safety-pause"[^>]*role="alert"/);
    assert.match(text(out), /Training paused for safety at 10:52\./);
    const running = security({ status: "ready", entries }, { ...snapshot, run: { run_id: "run-7", state: "running" } });
    assert.doesNotMatch(running, /safety-pause/);
  });

  test("says what the hub can see and can never see, truthfully for today's hub", () => {
    const sees = text(security({ status: "ready", entries: [] }).match(/data-testid="hub-sees".*?<\/section>/s)[0]);
    assert.match(sees, /What this hub can see/);
    assert.match(sees, /training scores per round/, "per-hospital scores still reach the hub: said, not hidden");
    assert.match(sees, /What it can never see Any patient record or value/);
    assert.match(sees, /Any hospital's own model during a run/);
  });

  test("signed check-ins per hospital, with a dot and words", () => {
    const rows = text(security({ status: "ready", entries: [] }).match(/data-testid="check-ins".*?<\/section>/s)[0]);
    assert.match(rows, /Harbour General hospital-a Signature verified/);
    assert.match(rows, /St Mary's hospital-b None since 09:00/);
  });

  test("each check-in shows the key it was signed with, how fresh it is, its rows and its place in the order", () => {
    const card = (snap) => security({ status: "ready", entries: [] }, snap).match(/data-testid="check-ins".*?<\/section>/s)[0];
    const harbour = text(card(snapshot).match(/<li[^>]*data-node="hospital-a".*?<\/li>/s)[0]);
    assert.match(harbour, /Harbour General hospital-a Signature verified/);
    assert.match(harbour, /Key SHA256:4f9a1c77e2/);
    assert.match(harbour, /Last signed message 3 s ago/);
    assert.match(harbour, /412 data rows/);
    assert.match(harbour, /In the training order/);
    const refused = { ...snapshot, proofs: [{ node_id: "hospital-b", status: "rejected", seconds_since_proof: 20,
      rejection: "signature does not match the key on record" }] };
    const mary = card(refused).match(/<li[^>]*data-node="hospital-b".*?<\/li>/s)[0];
    assert.match(mary, /data-testid="check-in-rejection"[^>]*>signature does not match the key on record</);
    assert.doesNotMatch(text(mary), /Key /, "no fingerprint line when the snapshot has none");
  });

  test("empty, loading and error states say what is going on", () => {
    assert.match(text(security({ status: "ready", entries: [] })), /Nothing recorded yet Joins, removals, runs/);
    assert.match(security({ status: "loading", entries: [] }), /Loading the activity log/);
    assert.match(text(security({ status: "error", entries: [] })), /Couldn't load the activity log\..*Try again/);
  });

  test("the raw log is one download away", () => {
    assert.match(security({ status: "ready", entries }), /href="\/api\/activity\/log\.csv"[^>]*download/);
  });
});

describe("the Settings tab", () => {
  const settings = { hub_address: "100.64.0.1:8100", installer_version: "v1.1.0", offline_after_s: 15,
    session_hours: 12, signed_in_as: "admin", invite_minutes: 240 };
  const render = (props) => renderToStaticMarkup(createElement(SettingsView,
    { username: "admin", onLogout: () => {}, snapshot, status: "ready", settings, ...props }));
  const card = (out, id) => text(out.match(new RegExp(`data-testid="${id}".*?</section>`, "s"))[0]);

  test("cards for the network, updates, the account and other people, from the hub's real settings", () => {
    const out = render();
    assert.match(card(out, "settings-network"), /Hub address 100\.64\.0\.1:8100 Members 2 hospitals in the training order Invites last 4 hours Offline after 15 seconds without a heartbeat/);
    assert.match(card(out, "settings-updates"), /Install scripts Release v1\.1\.0 Hospitals All 2 on v1\.1\.0/);
    assert.match(card(out, "settings-account"), /Signed in as admin Stays signed in 12 hours, then asks again/);
    assert.match(card(out, "settings-account"), /Sign out/);
    assert.match(card(out, "settings-people"), /Only you can sign in to this hub/);
  });

  test("a missing hub address, an unknown invite length and mixed versions are said plainly", () => {
    const mixed = { ...snapshot, proofs: [snapshot.proofs[0], { ...snapshot.proofs[1], message: { image_version: "v1.0.0" } }] };
    const out = render({ settings: { ...settings, hub_address: null, invite_minutes: null }, snapshot: mixed });
    assert.match(card(out, "settings-network"), /Hub address Not set Invites can't say where to connect/);
    assert.match(card(out, "settings-network"), /Invites last Unknown/);
    assert.match(card(out, "settings-updates"), /v1\.0\.0 : St Mary's .*v1\.1\.0 : Harbour General.*different versions/);
  });

  test("while loading or after an error, the account card still offers the way out", () => {
    assert.match(render({ status: "loading", settings: null }), /Loading settings/);
    const failed = text(render({ status: "error", settings: null }));
    assert.match(failed, /Couldn't load this hub's settings\./);
    assert.match(failed, /Signed in as admin .*Sign out/);
  });
});

test("the hub's console has no risk assessment page and no relay of patient inputs", () => {
  const src = (p) => fs.readFileSync(new URL(p, import.meta.url), "utf8");
  assert.ok(!fs.existsSync(new URL("./pages/Assessment.jsx", import.meta.url)));
  assert.doesNotMatch(src("./App.jsx"), /Assessment|assessment/);
  const server = src("../server/index.js");
  assert.doesNotMatch(server, /\/api\/assess|\/assess\$\{|relayAssess/, "the dashboard server relays no assessment");
  assert.doesNotMatch(src("./styles.css"), /\.assess-(result|bar|factors|ecg|file)|\.tier\b/, "no styles left for it");
  // the public pages no longer say the organiser's dashboard sends hospitals risk assessments
  assert.doesNotMatch(src("./components/Disclosure.jsx"), /risk assessment/i);
  assert.doesNotMatch(src("./pages/HowItWorks.jsx"), /risk assessment/i);
});
