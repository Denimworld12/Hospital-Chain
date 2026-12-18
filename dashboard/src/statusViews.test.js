// node --test: the topology map and the Start dialog, rendered for real through Vite's SSR loader (the project's
// own JSX transform and aliases): hospitals carry the same status words as the rest of the console, never "down",
// and Start anyway says what it costs.

import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let Topology;
let StartDialog;

before(async () => {
  server = await createServer({
    configFile: new URL("../vite.config.js", import.meta.url).pathname,
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  Topology = (await server.ssrLoadModule("/src/components/Topology.jsx")).default;
  StartDialog = (await server.ssrLoadModule("/src/components/StartDialog.jsx")).default;
});

after(() => server?.close());

// 12:00 on the test machine's own clock, so the HH:MM reads the same in any timezone
const NOON = new Date(2026, 11, 17, 12, 0, 0);
const chain = ["a", "b", "c", "x"];
const row = (id, status, age) => ({ node_id: id, display_name: `Hospital ${id.toUpperCase()}`, status,
  seconds_since_heartbeat: age, in_chain: true, chain, epoch: 1, current_round: 4, patients: 100 });
const snapshot = {
  generated_at: NOON.toISOString(),
  nodes: [row("a", "alive", 1), row("b", "down", 8), row("c", "down", 3 * 3600)], // x has no row: never reported
  topology: { chain, links: [], left: [], epoch: 1 },
};
const text = (markup) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ").trim();

test("map labels read Online's round, Reconnecting, Offline since HH:MM and Not connected yet", () => {
  const out = renderToStaticMarkup(createElement(Topology, { snapshot }));
  const labels = [...out.matchAll(/<text[^>]*class="topo__meta"[^>]*>(.*?)<\/text>/g)].map((m) => text(m[1]))
    .filter((t) => !/patients/.test(t));
  // no head/tail group in the label: that is a tooltip for experts (issue 61)
  assert.deepEqual(labels, ["1. round 4", "2. Reconnecting 8 s", "3. Offline since 09:00", "4. Not connected yet"]);
  assert.doesNotMatch(text(out), /\bdown\b/i, "no 'down' anywhere on the page");
});

test("map dots are coloured by the same status: reconnecting and never connected are not shown as offline", () => {
  const out = renderToStaticMarkup(createElement(Topology, { snapshot }));
  const dots = [...out.matchAll(/class="topo__dot topo__dot--([a-z-]+)"/g)].map((m) => m[1]);
  assert.deepEqual(dots, ["online", "reconnecting", "offline", "not-connected"]);
});

test("the legend gives each member its status as a dot plus words", () => {
  const out = renderToStaticMarkup(createElement(Topology, { snapshot }));
  const legend = text(out.match(/<ul class="topo__legend">.*?<\/ul>/s)[0]);
  assert.match(legend, /2\. Hospital B: Reconnecting 8 s/);
  assert.match(legend, /3\. Hospital C: Offline since 09:00 3 h ago/);
  assert.match(legend, /4\. x: Joined, not connected yet/);
});

test("the Start anyway note names who the run goes without and what it costs, under the reason", () => {
  const four = { ...snapshot, nodes: [...snapshot.nodes, row("x", "alive", 2)] }; // a, x online; b, c not
  const out = text(renderToStaticMarkup(createElement(StartDialog, { open: true, snapshot: four, connection: "live",
    onClose: () => {} })));
  assert.match(out, /^Start without Hospital B and Hospital C\? Hospital B: Reconnecting \(8 s\) Hospital C: Offline since 09:00 \(3 h ago\) /);
  assert.match(out, /A run started now waits for them at every round, and will most likely end without agreement\./);
  assert.match(out, /This start is recorded in the activity log with your name, the time, and which hospitals were not online\./);
  assert.doesNotMatch(out, /\(consensus\)/);
});

test("the Start dialog offers no Start anyway note when every hospital is online", () => {
  const all = { ...snapshot, nodes: chain.map((id) => row(id, "alive", 1)) };
  const out = text(renderToStaticMarkup(createElement(StartDialog, { open: true, snapshot: all, connection: "live",
    onClose: () => {} })));
  assert.doesNotMatch(out, /Start anyway/);
});
