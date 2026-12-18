// node --test: the Network tab (src/network.js, pages/Network.jsx), which replaces the Overview, Topology and Nodes
// pages. The pure parts are checked directly; the page is rendered for real through Vite's SSR loader (the project's
// own JSX transform and aliases), so the words a person reads are checked, not just the numbers behind them.

import { after, before, describe, test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import { attentionBanner, expiresText, memberRows, networkTiles, openInvites, readmitConsequences, removalDoneNotice,
  removeConsequences, rowStatusText, staleNote, trainingOrder } from "./network.js";

// 12:00 on the test machine's own clock, so "Offline since 09:00" reads the same in any timezone
const NOON = new Date(2026, 11, 17, 12, 0, 0);
const chain = ["hospital-a", "hospital-b", "hospital-c", "hospital-d"];
const node = (id, status, age, extra = {}) => ({ node_id: `hospital-${id}`, display_name: `Hospital ${id.toUpperCase()}`,
  status, seconds_since_heartbeat: age, in_chain: true, chain, epoch: 1, current_round: 4, patients: 100, ...extra });

function snap({ nodes, run = null, left = [], order = chain, ...rest } = {}) {
  return { generated_at: NOON.toISOString(), nodes, topology: { chain: order, links: [], left, epoch: 1 }, run, proofs: [],
    network_loss: [], comm: { round: 0, bytes_this_round: 0, failed_this_round: 0 }, ...rest };
}

// a: online, b: reconnecting, c: offline 3 h, d: listed in the chain but never reported; e: left the network
const mixed = snap({
  nodes: [node("a", "alive", 2), node("b", "down", 8), node("c", "down", 3 * 3600, { patients: 0 }),
    node("e", "down", 9000, { in_chain: false })],
  left: ["hospital-e"],
});
const allOnline = snap({ nodes: chain.map((id) => node(id.slice(-1), "alive", 1)) });

// what the directory has on record (server/snapshot.js hospitalsFrom): hospital-d enrolled as "Leeds Test Hospital"
// and has no node row yet; hospital-e is a kit hospital the organiser removed
const record = (id, extra = {}) => ({ node_id: id, display_name: id, enrolled: false, removed: false, removed_by: null,
  readmittable: false, ...extra });
const recorded = {
  ...mixed,
  hospitals: [record("hospital-a", { display_name: "Hospital A" }), record("hospital-b", { display_name: "Hospital B" }),
    record("hospital-c", { display_name: "Hospital C", enrolled: true }),
    record("hospital-d", { display_name: "Leeds Test Hospital", enrolled: true }),
    record("hospital-e", { display_name: "Hospital E", removed: true, removed_by: "arao", readmittable: true })],
};

describe("the member table", () => {
  test("lists the chain in training order with plain statuses, then who left", () => {
    const rows = memberRows(mixed);
    assert.deepEqual(rows.map((r) => [r.name, rowStatusText(r), r.position, r.removable]), [
      ["Hospital A", "Online (last heard 2 s ago)", 1, true],
      ["Hospital B", "Reconnecting (8 s)", 2, true],
      ["Hospital C", "Offline since 09:00 (3 h ago)", 3, true],
      ["hospital-d", "Joined, not connected yet", 4, true],
      ["Hospital E", "Left or removed", null, false],
    ]);
    assert.equal(rows[0].of, 4);
  });

  test("a member that has not connected goes by the name it enrolled with, not its id", () => {
    assert.equal(memberRows(recorded)[3].name, "Leeds Test Hospital");
    assert.equal(trainingOrder(recorded).members[3].name, "Leeds Test Hospital");
    const alone = { ...recorded, nodes: recorded.nodes.filter((n) => n.node_id !== "hospital-b"
      && n.node_id !== "hospital-c"), topology: { ...recorded.topology, chain: ["hospital-a", "hospital-d"] } };
    assert.equal(attentionBanner(alone).title, "Leeds Test Hospital has joined but has not connected yet.");
    assert.deepEqual(attentionBanner(alone).remove.name, "Leeds Test Hospital");
    assert.equal(removeConsequences(alone, "hospital-d").name, "Leeds Test Hospital");
  });

  test("a removed hospital reads Removed, counts no patients and offers Re-admit only for a kit hospital", () => {
    const rows = memberRows(recorded);
    const e = rows.find((r) => r.node_id === "hospital-e");
    assert.deepEqual([rowStatusText(e), e.patients, e.position, e.removable, e.readmittable],
      ["Removed (by arao)", null, null, false, true]);
    assert.ok(rows.filter((r) => r.inChain).every((r) => !r.readmittable));
    // an enrolled hospital that was removed is forgotten: it needs a new invite, not a Re-admit
    const forgotten = { ...recorded, hospitals: recorded.hospitals.map((h) => (h.node_id === "hospital-e"
      ? { ...h, enrolled: true, readmittable: false } : h)) };
    assert.equal(memberRows(forgotten).find((r) => r.node_id === "hospital-e").readmittable, false);
    // a removed kit hospital that never reached the observer has no node row; its record still lists it for Re-admit
    const unseen = { ...recorded, nodes: recorded.nodes.filter((n) => n.node_id !== "hospital-e"), topology:
      { ...recorded.topology, left: [] } };
    const u = memberRows(unseen).find((r) => r.node_id === "hospital-e");
    assert.deepEqual([u?.name, rowStatusText(u), u.inChain, u.readmittable], ["Hospital E", "Removed (by arao)", false, true]);
    assert.equal(memberRows(unseen).filter((r) => r.node_id === "hospital-e").length, 1);
    assert.equal(memberRows(recorded).filter((r) => r.node_id === "hospital-e").length, 1, "listed once, not twice");
    // a hospital that left on its own is not called removed, and its data does not count either
    assert.deepEqual(memberRows(mixed).find((r) => r.node_id === "hospital-e").patients, null);
  });

  test("shows the round only for online members while a run is in progress", () => {
    const running = { ...allOnline, run: { run_id: "r-1", state: "running", total_rounds: 20 } };
    assert.deepEqual(memberRows(running).map((r) => r.round), [4, 4, 4, 4]);
    assert.deepEqual(memberRows(allOnline).map((r) => r.round), [null, null, null, null]);
  });
});

describe("the tiles", () => {
  test("count who is online, who is ready to train and the open invites", () => {
    const invites = openInvites({ codes: [{ code_id: "AB12", state: "active" }, { code_id: "CD34", state: "used" }] });
    const tiles = Object.fromEntries(networkTiles(mixed, invites).map((t) => [t.key, [t.value, t.detail]]));
    assert.deepEqual(tiles, {
      online: ["1 of 4", "3 not online"],
      ready: ["1", "online with its data ready"],
      invites: ["1", "not used yet"],
    });
  });

  test("say the invites are loading, or that they didn't load, rather than show zero", () => {
    assert.equal(networkTiles(allOnline, null).find((t) => t.key === "invites").loading, true);
    assert.deepEqual(networkTiles(allOnline, undefined).find((t) => t.key === "invites").value, "Not known");
    assert.deepEqual(networkTiles(snap({ nodes: [], order: [] }), []).find((t) => t.key === "online").detail, "No hospitals yet");
  });
});

test("the training order dashes every link that touches a member not online", () => {
  const order = trainingOrder(mixed);
  assert.deepEqual(order.members.map((m) => [m.name, m.label]), [
    ["Hospital A", "Online"], ["Hospital B", "Reconnecting (8 s)"], ["Hospital C", "Offline since 09:00"],
    ["hospital-d", "Not connected yet"],
  ]);
  assert.deepEqual(order.links.map((l) => l.down), [true, true, true]);
  assert.deepEqual(trainingOrder(allOnline).links.map((l) => l.down), [false, false, false]);
});

describe("removing a member", () => {
  test("names the neighbours that bridge, what the hospital keeps, and that it is recorded under your name", () => {
    assert.deepEqual(removeConsequences(recorded, "hospital-b", "arao").lines, [
      "Hospital A and Hospital C will exchange updates with each other instead.",
      "Hospital B keeps its own data and any model it has already received. It stays out, even if its computer "
        + "starts again, until you re-admit it here.",
      "This is recorded in the activity log under your name (arao).",
    ]);
    // an enrolled hospital is forgotten by the hub: it comes back only with a new invite
    assert.equal(removeConsequences(recorded, "hospital-c").lines[1],
      "Hospital C keeps its own data and any model it has already received. To come back it needs a new invite.");
  });

  test("once done, the notice says what happened to the order, an end hospital included", () => {
    const middle = removeConsequences(mixed, "hospital-b");
    const end = removeConsequences(mixed, "hospital-d");
    assert.equal(removalDoneNotice([middle]),
      "Hospital B is out of the network. Hospital A and Hospital C now exchange updates with each other.");
    assert.equal(removalDoneNotice([end]), "hospital-d is out of the network. Hospital C is now the last in the training order.");
    assert.doesNotMatch(removalDoneNotice([end]), /neighbours|each other/);
  });

  test("re-admitting says who removed it, when it comes back, and that it is recorded under your name", () => {
    assert.deepEqual(readmitConsequences(recorded, "hospital-e", "arao"), { name: "Hospital E", lines: [
      "Hospital E was removed by arao. Until now the hub has turned it away.",
      "Once re-admitted, it rejoins the training order the next time its computer connects to the hub. If it is "
        + "running now, that takes about 15 seconds.",
      "This is recorded in the activity log under your name (arao).",
    ] });
  });

  test("re-admitting during a run says the hospital joins at the end of the training order", () => {
    const running = { ...recorded, run: { run_id: "r-7", state: "running", total_rounds: 20 } };
    assert.ok(readmitConsequences(running, "hospital-e", "arao").lines.includes(
      "Run r-7 is in progress: Hospital E joins at the end of the training order."));
    assert.ok(!readmitConsequences(recorded, "hospital-e").lines.some((l) => /in progress/.test(l)));
  });

  test("at either end of the order, the next one in becomes the end; during a run, the run carries on", () => {
    assert.equal(removeConsequences(mixed, "hospital-a").bridge, "Hospital B becomes the first in the training order.");
    assert.equal(removeConsequences(mixed, "hospital-d").bridge, "Hospital C becomes the last in the training order.");
    const running = { ...mixed, run: { run_id: "r-7", state: "running", total_rounds: 20 } };
    assert.ok(removeConsequences(running, "hospital-c", "arao").lines.includes("Run r-7 carries on without Hospital C."));
  });
});

describe("the attention banner", () => {
  test("leads with the first problem, offers to remove the first member not online, and Runs", () => {
    const banner = attentionBanner(mixed);
    assert.equal(banner.title, "Hospital B is reconnecting (connection lost 8 s ago).");
    assert.equal(banner.to, null, "the member is in the table on this page: no link away");
    assert.deepEqual(banner.more.map((i) => i.text), ["Hospital C has been offline since 09:00 (3 h ago).",
      "hospital-d has joined but has not connected yet."]);
    assert.deepEqual(banner.remove, { node_id: "hospital-b", name: "Hospital B", state: "reconnecting" });
    assert.equal(banner.runs, true);
  });

  test("is absent when nothing needs attention, and links elsewhere for a refused check-in", () => {
    assert.equal(attentionBanner(allOnline), null);
    const refused = { ...allOnline, proofs: [{ node_id: "hospital-a", display_name: "Hospital A", status: "rejected" }] };
    const banner = attentionBanner(refused);
    assert.equal(banner.to, "/app/security/check-ins");
    assert.equal(banner.remove, null);
  });
});

test("open invites are the active codes, newest first, with when they expire", () => {
  const listing = { codes: [
    { code_id: "OLD1", state: "active", created_at: 100 }, { code_id: "USED", state: "used", created_at: 300 },
    { code_id: "NEW1", state: "active", created_at: 200 }, { code_id: "GONE", state: "revoked", created_at: 400 },
  ] };
  assert.deepEqual(openInvites(listing).map((c) => c.code_id), ["NEW1", "OLD1"]);
  assert.deepEqual(openInvites(null), []);
  const at = new Date(2026, 11, 17, 16, 20).getTime() / 1000;
  assert.equal(expiresText(at, NOON.getTime()), "Expires today at 16:20");
  assert.equal(expiresText(at + 86400, NOON.getTime()), "Expires 18 Dec at 16:20");
});

test("without the live connection the page says it shows the last-known data, and when that was", () => {
  assert.equal(staleNote(mixed, "live"), null);
  assert.equal(staleNote(null, "reconnecting"), null);
  assert.equal(staleNote(mixed, "reconnecting"),
    "Lost the live connection to your hub. Showing what it last sent, at 12:00. This reconnects by itself.");
});

describe("the Network page, rendered", () => {
  let server;
  let Network;
  let CheckIns;

  before(async () => {
    server = await createServer({
      configFile: new URL("../vite.config.js", import.meta.url).pathname,
      server: { middlewareMode: true },
      appType: "custom",
      logLevel: "silent",
    });
    Network = (await server.ssrLoadModule("/src/pages/Network.jsx")).default;
    CheckIns = (await server.ssrLoadModule("/src/pages/CheckIns.jsx")).default;
  });

  after(() => server?.close());

  const render = (props) => renderToStaticMarkup(createElement(Network, { connection: "live", username: "arao",
    onStart() {}, ...props }));
  const text = (markup) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ").trim();

  test("shows the banner, the next step, the tiles, the members with Remove, the training order and the invites", () => {
    const out = render({ snapshot: mixed });
    const words = text(out);
    assert.match(words, /Needs attention: Hospital B is reconnecting \(connection lost 8 s ago\)\./);
    assert.match(out, /data-testid="attention-remove"[^>]*>Remove Hospital B\.\.\./);
    assert.match(out, /data-testid="next-action" data-kind="wait"/);
    assert.match(words, /Online now 1 of 4/);
    assert.match(words, /Ready to train 1/);
    // the members table: one row each, status as dot plus words, a Remove for each chain member only
    const members = [...out.matchAll(/<tr data-node="([^"]+)" data-member="([^"]+)"/g)].map((m) => [m[1], m[2]]);
    assert.deepEqual(members, [["hospital-a", "online"], ["hospital-b", "reconnecting"], ["hospital-c", "offline"],
      ["hospital-d", "not-connected"], ["hospital-e", "left"]]);
    assert.match(words, /Hospital C Offline since 09:00 3 h ago Not reported yet 3 of 4/);
    assert.deepEqual([...out.matchAll(/data-testid="remove-(hospital-[^"]+)"/g)].map((m) => m[1]),
      ["hospital-a", "hospital-b", "hospital-c", "hospital-d"]);
    // the training order: offline and unconnected members, and the links to them, drawn dashed
    assert.deepEqual([...out.matchAll(/class="order__item order__item--([a-z-]+)"/g)].map((m) => m[1]),
      ["online", "reconnecting", "offline", "not-connected"]);
    assert.equal([...out.matchAll(/order__link order__link--down/g)].length, 3);
    assert.match(out, /data-testid="open-invites"/);
    // the old pages' words are gone: no "stale", no "down", no "Nodes" page to go to
    assert.doesNotMatch(words, /\bstale\b|\bdown\b|on Nodes/i);
  });

  test("a removed kit hospital's row says Removed, counts no patients and offers Re-admit", () => {
    const out = render({ snapshot: recorded });
    const words = text(out);
    assert.match(out, /<tr data-node="hospital-e" data-member="removed"/);
    assert.match(words, /Hospital E Removed by arao Not counted Not in the order Re-admit\.\.\./);
    assert.deepEqual([...out.matchAll(/data-testid="readmit-(hospital-[^"]+)"/g)].map((m) => m[1]), ["hospital-e"]);
    assert.match(words, /Leeds Test Hospital Joined, not connected yet/);
    assert.doesNotMatch(words, /hospital-d/);
  });

  test("with nobody joined, says so and offers to invite a hospital", () => {
    const words = text(render({ snapshot: snap({ nodes: [], order: [] }) }));
    assert.match(words, /No hospitals yet/);
    assert.match(words, /Invite a hospital/);
  });

  test("before the first snapshot, says it is connecting; without the live connection, greys the last-known data", () => {
    assert.match(text(render({ snapshot: null, connection: "connecting" })), /Connecting to your hub/);
    const out = render({ snapshot: mixed, connection: "reconnecting" });
    assert.match(out, /class="section network network--stale"/);
    assert.match(text(out), /Showing what it last sent, at 12:00/);
    // no Remove offered from a banner built on data that may be out of date
    assert.doesNotMatch(out, /data-testid="attention-remove"/);
  });

  test("without the live connection, Remove is disabled and says why; live, it is enabled", () => {
    const off = render({ snapshot: mixed, connection: "reconnecting" });
    const removes = (out) => [...out.matchAll(/<button[^>]*data-testid="remove-(?!confirm)[^>]*>/g)].map((m) => m[0]);
    assert.equal(removes(off).length, 4);
    assert.ok(removes(off).every((b) => /aria-disabled="true"/.test(b)));
    assert.match(text(off), /Remove and Re-admit are off\. Needs the live connection to your hub/);
    const on = render({ snapshot: mixed });
    assert.equal(removes(on).length, 4);
    assert.ok(removes(on).every((b) => !/aria-disabled/.test(b)));
    assert.doesNotMatch(text(on), /Remove and Re-admit are off/);
  });

  test("Security check-ins show no round-trip times or clock skew to the organiser", () => {
    const proofs = [{ node_id: "hospital-a", display_name: "Hospital A", status: "verified", seconds_since_proof: 3,
      message: { data_rows: 50, neighbours_rtt_ms: { "hospital-b": 12 }, clock_skew_s: 500 } }];
    const out = text(renderToStaticMarkup(createElement(CheckIns, { snapshot: { ...allOnline, proofs } })));
    assert.match(out, /Hospital A/);
    assert.doesNotMatch(out, /round trip|round-trip|12 ms|clock (behind|ahead)/i);
  });
});
