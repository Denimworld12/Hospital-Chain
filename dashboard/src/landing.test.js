// node --test: the public landing page (src/landing.js, pages/Landing.jsx): its four ways in, its honest
// limits, numbers that match the measured results, and that it stays a static page.

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  ACTIONS, DEMO, HONEST_LIMITS, HOW_IT_WORKS, JOIN, LARGE_MODEL_RATIO, NAV, PAYLOAD_RATIO, PROOF, STEPS, WAYS_IN, action,
} from "./landing.js";
import { SIGN_IN } from "./routes.js";

const page = readFileSync(new URL("./pages/Landing.jsx", import.meta.url), "utf8");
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
  assert.match(page, /HONEST_LIMITS/);
  // "blockchain" appears only to say MedChain is not one
  const words = JSON.stringify({ ACTIONS, NAV, STEPS, PROOF, WAYS_IN }) + page;
  assert.doesNotMatch(words, /blockchain/i);
});

test("the proof strip's compression numbers are the measured ones", () => {
  const ratios = summary.payload_ratio_vs_32bit;
  assert.equal(Number(ratios.measured_d16_b2.toFixed(1)), PAYLOAD_RATIO);
  const largest = Math.max(...ratios.by_bits["2"].map((r) => r.ratio));
  assert.ok(largest < LARGE_MODEL_RATIO && Math.round(largest) === LARGE_MODEL_RATIO, String(largest));
  assert.match(PROOF[0].figure, new RegExp(`^${PAYLOAD_RATIO}`));
  assert.match(PROOF[0].body, /close to 16×/);
});

test("the landing page is static: no form, no join code field, no API call, no WebSocket", () => {
  for (const banned of [/<form/, /<input/, /<textarea/, /fetch\(/, /WebSocket/, /useSnapshot/, /useAuth/, /\/api\//]) {
    assert.doesNotMatch(page, banned, String(banned));
  }
  // the join code goes into the installer on the hospital's computer, and the page says so
  assert.match(page, /never into this site/);
  assert.match(WAYS_IN.find((w) => w.id === "join").body, /never into this site/);
});
