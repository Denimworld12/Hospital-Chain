// node --test: the public landing page (src/landing.js, pages/Landing.jsx): its four ways in, its honest
// limits, numbers that match the measured results, and that it stays a static page.

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";
import {
  ACTIONS, DEMO, HONEST_LIMITS, HOW_IT_WORKS, JOIN, LARGE_MODEL_RATIO, NAV, PAYLOAD_RATIO, PROOF, STEPS, WAYS_IN, action,
} from "./landing.js";
import { SIGN_IN } from "./routes.js";

const root = fileURLToPath(new URL("..", import.meta.url));
const vite = await createServer({ root, configFile: `${root}/vite.config.js`, server: { middlewareMode: true }, appType: "custom", logLevel: "silent" });
const { renderToStaticMarkup } = await vite.ssrLoadModule("react-dom/server");
const { createElement } = await vite.ssrLoadModule("react");
const { default: Landing } = await vite.ssrLoadModule("/src/pages/Landing.jsx");
const html = renderToStaticMarkup(createElement(Landing));
const text = html.replace(/<[^>]+>/g, " ").replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, " ");
const hrefs = [...html.matchAll(/<a [^>]*href="([^"]*)"/g)].map((m) => m[1]);
test.after(() => vite.close());
const summary = JSON.parse(readFileSync(new URL("../../experiments/out/summary.json", import.meta.url), "utf8"));

test("the landing page offers four ways in: the demo, joining as a hospital, how it works, sign in", () => {
  assert.deepEqual(ACTIONS.map((a) => [a.label, a.to]), [
    ["View the demo", DEMO],
    ["Join as a hospital", JOIN],
    ["How it works", HOW_IT_WORKS],
    ["Sign in", SIGN_IN],
  ]);
  assert.deepEqual([DEMO, JOIN, HOW_IT_WORKS, SIGN_IN], ["/demo", "/join", "/how-it-works", "/signin"]);
  // the demo is the one filled button; none of them leaves the site
  assert.deepEqual(ACTIONS.filter((a) => a.variant === "primary").map((a) => a.id), ["demo"]);
  for (const a of [...ACTIONS, ...NAV]) assert.match(a.to, /^\/[a-z-]*$/, a.label);
  for (const w of WAYS_IN) assert.ok(action(w.id), w.id);
});

test("the four steps say what travels and what stays home", () => {
  assert.equal(STEPS.length, 4);
  const text = STEPS.map((s) => s.body).join(" ");
  assert.match(text, /own patients/);
  assert.match(text, /signed, compressed model updates/);
  assert.match(text, /only to the hospital's neighbours/);
  assert.match(text, /one-time code/);
  assert.match(text, /leave/);
});

test("the honest-limits line says research, public data, not clinical, not a blockchain", () => {
  assert.match(HONEST_LIMITS, /research network/i);
  assert.match(HONEST_LIMITS, /public UCI/);
  assert.match(HONEST_LIMITS, /Not a clinical product/);
  assert.match(HONEST_LIMITS, /not a blockchain/);
  assert.match(html, /data-testid="honest-limits"/);
  assert.ok(text.includes("Not a clinical product."), "the rendered page shows the honest limits");
  // "blockchain" appears only to say MedChain is not one
  assert.equal([...text.matchAll(/blockchain/gi)].length, 1);
  assert.match(text, /not a blockchain/);
});

test("the proof strip's compression numbers are the measured ones", () => {
  const ratios = summary.payload_ratio_vs_32bit;
  assert.equal(Number(ratios.measured_d16_b2.toFixed(1)), PAYLOAD_RATIO);
  const largest = Math.max(...ratios.by_bits["2"].map((r) => r.ratio));
  assert.ok(largest < LARGE_MODEL_RATIO && Math.round(largest) === LARGE_MODEL_RATIO, String(largest));
  assert.match(PROOF[0].figure, new RegExp(`^${PAYLOAD_RATIO}`));
  assert.ok(PROOF[0].body.includes(`${LARGE_MODEL_RATIO}×`));
});

test("the rendered landing page is static and links to the four ways in", () => {
  assert.doesNotMatch(html, /<(form|input|textarea|select|button|script)\b/);
  for (const to of [DEMO, JOIN, HOW_IT_WORKS, SIGN_IN]) assert.ok(hrefs.includes(to), to);
  for (const h of hrefs) assert.match(h, /^\//, "no link leaves the site");
  for (const label of ["View the demo", "Join as a hospital", "How it works", "Sign in"]) assert.ok(text.includes(label), label);
  // the join code goes into the installer on the hospital's computer, and the page says so
  assert.match(text, /never into this site/);
});

test("the rendered page carries the four steps and the proof strip", () => {
  for (const phrase of ["own patients", "signed, compressed model updates", "one-time code", "5.3×", "TLS", "16×"]) {
    assert.ok(text.includes(phrase), phrase);
  }
});
