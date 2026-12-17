// node --test: what the demo page says when its stream is refused (src/demoState.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { gzipSync } from "node:zlib";
import { canDecode, decodeFrame, demoConnection, hubAnswer } from "./demoState.js";

const DEMO_HUB_ME = { authenticated: false, username: null, account_exists: false, demo_hub: true };
const REAL_HUB_ME = { authenticated: false, username: null, account_exists: true };

test("a demo hub that refuses the stream is full, not a hub without a demo", () => {
  assert.equal(demoConnection(DEMO_HUB_ME, { opened: false }), "busy");
  assert.equal(demoConnection(DEMO_HUB_ME, { opened: true }), "reconnecting");
});

test("only a hub that says it is not a demo hub is reported as having no demo", () => {
  assert.equal(demoConnection(REAL_HUB_ME, { opened: false }), "unavailable");
  assert.equal(demoConnection({ ...REAL_HUB_ME, authenticated: true, username: "admin" }, { opened: false }), "unavailable");
});

test("a hub that could not be asked (a network blip) is retried, not judged", () => {
  assert.equal(demoConnection(null, { opened: false }), "reconnecting");
  assert.equal(demoConnection(undefined, { opened: true }), "reconnecting");
});

test("an error from a proxy in front of the demo hub is retried, even with a JSON body that is not the hub's", async () => {
  const ask = async (res) => demoConnection(await hubAnswer(res), { opened: false });
  assert.equal(await ask(new Response(JSON.stringify({ error: "rate limited" }), { status: 429 })), "reconnecting");
  assert.equal(await ask(new Response(JSON.stringify(DEMO_HUB_ME), { status: 503 })), "reconnecting");
  assert.equal(await ask(new Response(JSON.stringify(DEMO_HUB_ME))), "busy");
  assert.equal(await ask(new Response(JSON.stringify(REAL_HUB_ME))), "unavailable");
});

test("the demo stream's frames read back: JSON text, and gzipped JSON in a binary frame", async () => {
  const msg = { type: "snapshot", data: { nodes: [{ node_id: "a" }], note: "é".repeat(2000) } };
  assert.deepEqual(await decodeFrame(JSON.stringify(msg)), msg);
  const zipped = gzipSync(JSON.stringify(msg));
  assert.deepEqual(await decodeFrame(zipped.buffer.slice(zipped.byteOffset, zipped.byteOffset + zipped.length)), msg);
  await assert.rejects(decodeFrame(new Uint8Array([1, 2, 3]).buffer));
});

test("a browser that cannot unzip the stream is told so instead of being shown an empty live demo", () => {
  assert.equal(canDecode(), true, "node, like current browsers, has DecompressionStream");
  assert.equal(canDecode({}), false);
});
