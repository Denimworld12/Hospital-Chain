// node --test: the public landing page (src/landing.js, pages/Landing.jsx), rendered: its four ways in
// (every link opens a real page), its honest copy, numbers that match the measured results, its heading
// structure, and that neither it nor anything it imports talks to the server.

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";
import { ACTIONS, LARGE_MODEL_RATIO, PAYLOAD_RATIO } from "./landing.js";
import { HOW_IT_WORKS, JOIN, SIGN_IN, resolve } from "./routes.js";

const root = fileURLToPath(new URL("..", import.meta.url));
const src = fileURLToPath(new URL(".", import.meta.url));
const vite = await createServer({ root, configFile: `${root}/vite.config.js`, server: { middlewareMode: true }, appType: "custom", logLevel: "silent" });
const { renderToStaticMarkup } = await import("react-dom/server");
const { createElement } = await import("react");
const { default: Landing } = await vite.ssrLoadModule("/src/pages/Landing.jsx");
// every module of the UI's own code that rendering the landing page loaded (its whole import graph)
const loaded = [...vite.moduleGraph.idToModuleMap.keys()].filter((id) => id.startsWith(src) && /\.jsx?$/.test(id));
const html = renderToStaticMarkup(createElement(Landing));
const text = html.replace(/<[^>]+>/g, " ").replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, " ");
const hrefs = [...html.matchAll(/<a [^>]*href="([^"]*)"/g)].map((m) => m[1]);
const count = (re) => [...html.matchAll(re)].length;
test.after(() => vite.close());
const summary = JSON.parse(readFileSync(new URL("../../experiments/out/summary.json", import.meta.url), "utf8"));

test("every link on the landing page opens a real page of the site", () => {
  assert.ok(hrefs.length >= 8, String(hrefs.length));
  for (const h of hrefs) {
    assert.match(h, /^\/[a-z-]*$/, `${h} stays on the site`);
    const route = resolve(h);
    assert.ok(route.kind && !route.redirect, `${h} resolves to a page, not a redirect`);
  }
  for (const to of [JOIN, HOW_IT_WORKS, SIGN_IN]) assert.ok(hrefs.includes(to), to);
});

test("the four ways in: join as a hospital (first), how it works, the demo (coming soon, not a link), sign in", () => {
  assert.deepEqual(ACTIONS.map((a) => a.label), ["Join as a hospital", "How it works", "Demo coming soon", "Sign in"]);
  assert.match(html, /<a [^>]*class="pill pill--primary"[^>]*href="\/join"[^>]*>Join as a hospital<\/a>/);
  // the demo is not built: it shows as text, and nothing links to it
  assert.ok(count(/>Demo coming soon</g) >= 2, "hero and card both say the demo is coming");
  assert.doesNotMatch(html, /<a [^>]*>Demo coming soon/);
  assert.ok(!hrefs.some((h) => h.includes("demo")), "no link to the unbuilt demo");
  assert.doesNotMatch(text, /View the demo/i);
});

test("the copy claims no more privacy than the system gives", () => {
  for (const overclaim of [/patient records sent/i, /never leave/i, /no central server sees/i, /only model updates travel/i,
    /guarantee/i, /blockchain(?<!not a blockchain)/i]) {
    assert.doesNotMatch(text, overclaim, String(overclaim));
  }
  assert.doesNotMatch(html, /guarantee/i);
  // what is true: training sends no rows, the hub hands out the public slices, and what else leaves
  assert.match(text, /Training never sends a patient row anywhere/);
  assert.match(text, /hub hands each hospital its slice of the public UCI data once, when it enrols/);
  assert.match(text, /hub also gets training numbers \(loss, accuracy, row counts\) and, when it asks, model weights, never rows/);
  assert.match(text, /a signed proof of where each node runs and, when it asks, model weights/);
  assert.match(text, /no central server trains the model/);
  assert.match(html, /<a [^>]*href="\/how-it-works"[^>]*>what leaves a hospital<\/a>/);
});

test("the honest-limits line says research, public data, not clinical, not a blockchain", () => {
  assert.match(html, /data-testid="honest-limits"/);
  assert.match(text, /A research network on public UCI heart-disease data\. Not a clinical product\./);
  assert.match(text, /"Chain" means the training topology, not a blockchain\./);
  assert.equal(count(/blockchain/gi), 1);
});

test("the proof strip's compression numbers are the measured ones, and say which is arithmetic", () => {
  const ratios = summary.payload_ratio_vs_32bit;
  assert.equal(Number(ratios.measured_d16_b2.toFixed(1)), PAYLOAD_RATIO);
  const largest = Math.max(...ratios.by_bits["2"].map((r) => r.ratio));
  assert.ok(largest < LARGE_MODEL_RATIO && Math.round(largest) === LARGE_MODEL_RATIO, String(largest));
  assert.ok(text.includes(`${PAYLOAD_RATIO}×`), "the measured ratio is shown");
  assert.match(text, /today's model size \(2-bit Q-GADMM, measured\); packet arithmetic puts it near 16× for much larger models/);
});

test("the page has one h1, a heading per section, and a heading per step and per path", () => {
  assert.equal(count(/<h1[ >]/g), 1);
  assert.equal(count(/<h2[ >]/g), 2);
  assert.equal(count(/<h3[ >]/g), 4 + 3);
  assert.equal(count(/<li class="card landing__step"/g), 4);
});

test("the landing page is static: no form, and nothing it loads calls /api or opens a WebSocket", () => {
  assert.doesNotMatch(html, /<(form|input|textarea|select|button|script)\b/);
  assert.match(text, /never into this site/);
  // server rendering runs no effects, so check the code itself: every module of the page's import graph
  assert.ok(loaded.some((id) => id.endsWith("/pages/Landing.jsx")) && loaded.length >= 4, loaded.join(" "));
  for (const id of loaded) {
    const code = readFileSync(id, "utf8");
    for (const banned of [/\bfetch\s*\(/, /WebSocket/, /XMLHttpRequest/, /EventSource/, /sendBeacon/, /useSnapshot/, /useAuth/, /["'`]\/(api|ws)\b/]) {
      assert.doesNotMatch(code, banned, `${id.slice(src.length)}: ${banned}`);
    }
  }
});
