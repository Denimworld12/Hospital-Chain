// node --test: the demo hub (server/demo-hub.js, server/demo.js): a recorded network on a loop, public and
// read-only. The loop is driven with explicit times; the hub runs for real on a free port, with no Postgres.

import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { gunzipSync } from "node:zlib";
import WebSocket from "ws";
import { DemoLoop } from "./demo.js";
import { DEMO_WS, addressKey, clientAddress, demoApi, frame, positiveInt, startDemoHub, trustedProxies } from "./demo-hub.js";
import { encodeRecording } from "./replay.js";

const snap = (round, chain) => ({
  engine: "Q-GADMM (b=2)",
  nodes: chain.map((id) => ({ node_id: id, url: `https://${id}`, status: "alive", current_round: round })),
  topology: { chain, links: [], left: [] },
  run: { run_id: "run-1", state: round < 3 ? "running" : "completed", total_rounds: 400 },
  proofs: [],
  audit: [],
});
// three frames over 2 s (A - B - C, then D joins), and a send every half second
const recording = encodeRecording(
  [{ t: 0, snapshot: snap(1, ["a", "b", "c"]) }, { t: 1, snapshot: snap(2, ["a", "b", "c", "d"]) },
    { t: 2, snapshot: snap(3, ["a", "b", "c", "d"]) }],
  [0.5, 1, 1.5, 2].map((t) => ({ t, rows: [{ sender: "a", receiver: "b", payload_bytes: 12, round: 1, status: "delivered" }] })),
);

test("the loop plays the recording, holds the finished run, then starts over", () => {
  const loop = new DemoLoop(recording, { holdS: 3 });
  assert.equal(loop.duration, 2);
  assert.equal(loop.period, 5);
  assert.deepEqual([0, 1500, 2000, 4999, 5000, 6200, 12000].map((ms) => loop.position(ms)), [
    { pass: 1, t: 0 }, { pass: 1, t: 1.5 }, { pass: 1, t: 2 }, { pass: 1, t: 2 }, { pass: 2, t: 0 }, { pass: 2, t: 1.2 },
    { pass: 3, t: 2 },
  ]);
  const s = loop.snapshotAt(1500, new Date("2026-12-17T00:00:00Z"));
  assert.deepEqual(s.topology.chain, ["a", "b", "c", "d"]);
  assert.equal(s.generated_at, "2026-12-17T00:00:00.000Z");
  assert.deepEqual(s.demo, { pass: 1, t: 1.5, duration: 2, ended: false });
  assert.ok(s.nodes.every((n) => !("url" in n)), "frames are the public ones");
  assert.equal(loop.snapshotAt(4000).demo.ended, true);
  assert.equal(loop.snapshotAt(4000).run.state, "completed");
  assert.deepEqual(loop.snapshotAt(5100).topology.chain, ["a", "b", "c"], "the next pass starts again from three");
});

test("the loop's sends come once each, across a restart too, with ids unique per pass", () => {
  const loop = new DemoLoop(recording, { holdS: 3 });
  assert.deepEqual(loop.updatesBetween(0, 1000).map((r) => r.id), ["1-demo-0", "1-demo-1"]);
  assert.deepEqual(loop.updatesBetween(1000, 1000), []);
  assert.deepEqual(loop.updatesBetween(1800, 5600).map((r) => r.id), ["1-demo-3", "2-demo-0"]);
  const row = loop.updatesBetween(0, 600)[0];
  assert.deepEqual({ ...row, id: null }, { id: null, sender: "a", receiver: "b", payload_bytes: 12, round: 1, status: "delivered" });
});

test("the demo hub has no accounts and nothing to control: every /api route but /api/auth/me is refused", () => {
  assert.deepEqual(demoApi("GET", "/api/auth/me"), {
    status: 200, body: { authenticated: false, username: null, account_exists: false, demo_hub: true },
  });
  for (const [method, route] of [["POST", "/api/auth/login"], ["GET", "/api/snapshot"], ["GET", "/api/model"],
    ["POST", "/api/round/start"], ["GET", "/api/activity"], ["GET", "/api/settings"], ["GET", "/api/admin/join-codes"], ["POST", "/api/auth/me"]]) {
    assert.equal(demoApi(method, route).status, 403, `${method} ${route}`);
  }
});

let dist;
let recordingFile;
const SHIPPED = fileURLToPath(new URL("./demo-recording.json", import.meta.url));
const hubs = [];

const freePort = () => new Promise((resolve) => {
  const s = net.createServer().listen(0, "127.0.0.1", () => {
    const p = s.address().port;
    s.close(() => resolve(p));
  });
});

// a demo hub on a free port: { base ("127.0.0.1:port"), hub }
async function startHub(opts = {}) {
  const port = await freePort();
  const hub = startDemoHub({ port, dist, recording: recordingFile, holdS: 1, maxClients: 2, maxPerAddress: 10, tickMs: 100,
    updatesMs: 50, ...opts });
  hubs.push(hub);
  await new Promise((resolve) => hub.server.once("listening", resolve));
  return { base: `127.0.0.1:${port}`, hub };
}

let base;
before(async () => {
  dist = fs.mkdtempSync(path.join(os.tmpdir(), "medchain-demo-dist-"));
  fs.writeFileSync(path.join(dist, "index.html"), "<!doctype html>");
  recordingFile = path.join(dist, "..", `${path.basename(dist)}-recording.json`);
  fs.writeFileSync(recordingFile, JSON.stringify(recording));
  ({ base } = await startHub());
});

after(() => {
  for (const hub of hubs) hub.close();
  fs.rmSync(dist, { recursive: true, force: true });
  fs.rmSync(recordingFile, { force: true });
});

const open = (route, at = base, options = {}) => new Promise((resolve, reject) => {
  const ws = new WebSocket(`ws://${at}${route}`, options);
  const messages = [];
  // a large message comes gzipped in a binary frame (what the page unzips: src/demoState.js), a small one as text
  ws.on("message", (raw, binary) => messages.push(JSON.parse(String(binary ? gunzipSync(raw) : raw))));
  ws.frames = [];
  ws.on("message", (raw, binary) => ws.frames.push({ binary, bytes: raw.length }));
  ws.once("open", () => resolve({ ws, messages }));
  ws.once("unexpected-response", (_req, res) => reject(new Error(String(res.statusCode))));
  ws.once("error", reject);
});

// A bare WebSocket handshake over TCP: a client that never answers a ping and, with read: false, never reads.
const rawViewer = (at, { read = true } = {}) => new Promise((resolve, reject) => {
  const socket = net.connect(Number(at.split(":")[1]), "127.0.0.1", () => {
    socket.write(`GET ${DEMO_WS} HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n`
      + "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n");
  });
  socket.on("error", () => {});
  socket.once("data", (d) => {
    if (!String(d).startsWith("HTTP/1.1 101")) return reject(new Error(String(d).split("\r\n")[0]));
    if (read) socket.on("data", () => {});
    else socket.pause();
    resolve(socket);
  });
});

const until = async (check, ms, what) => {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (check()) return;
    await new Promise((r) => setTimeout(r, 25));
  }
  assert.fail(`timed out: ${what}`);
};

test("anyone can watch the demo stream, with no session: snapshots and sends of the recorded network", async () => {
  const { ws, messages } = await open(DEMO_WS, base, { perMessageDeflate: true });
  assert.equal(ws.extensions, "", "no permessage-deflate (a zlib stream per viewer), even when offered");
  await new Promise((r) => setTimeout(r, 1300));
  ws.close();
  const snapshots = messages.filter((m) => m.type === "snapshot").map((m) => m.data);
  assert.ok(snapshots.length >= 5);
  assert.equal(snapshots[0].demo.pass, 1);
  assert.ok(snapshots.some((s) => s.topology.chain.length === 4), "the fourth hospital joins");
  assert.ok(messages.some((m) => m.type === "update" && m.data[0].sender === "a"));
});

test("the demo hub serves the UI, refuses the rest, and caps how many watch at once", async () => {
  const page = await fetch(`http://${base}/demo/training`);
  assert.equal(page.status, 200);
  assert.equal(await page.text(), "<!doctype html>");
  assert.equal((await fetch(`http://${base}/api/snapshot`)).status, 403);
  assert.equal((await fetch(`http://${base}/api/round/start`, { method: "POST" })).status, 403);
  assert.equal((await fetch(`http://${base}/demo`, { method: "POST" })).status, 405);
  assert.deepEqual(await (await fetch(`http://${base}/api/auth/me`)).json(),
    { authenticated: false, username: null, account_exists: false, demo_hub: true });
  await assert.rejects(open("/ws"), /404/, "no hub snapshot stream here: only /demo/ws");
  const a = await open(DEMO_WS);
  const b = await open(DEMO_WS);
  await assert.rejects(open(DEMO_WS), /503/, "a third viewer waits for a free place");
  a.ws.close();
  b.ws.close();
});

test("one client cannot take every place: a few viewers per address, and the next one from it is refused", async () => {
  const { base: at } = await startHub({ maxClients: 50, maxPerAddress: 3 });
  const mine = [await open(DEMO_WS, at), await open(DEMO_WS, at), await open(DEMO_WS, at)];
  await assert.rejects(open(DEMO_WS, at), /429/, "a fourth socket from the same address");
  mine[0].ws.close();
  await new Promise((r) => setTimeout(r, 100));
  const again = await open(DEMO_WS, at); // its place is free again once one closes
  again.ws.close();
  for (const m of mine.slice(1)) m.ws.close();
});

test("malformed upgrades do not use up an address's places", async () => {
  const { base: at } = await startHub({ maxClients: 50, maxPerAddress: 2 });
  for (let i = 0; i < 4; i++) {
    await new Promise((resolve) => {
      const c = net.connect(Number(at.split(":")[1]), "127.0.0.1", () => c.write(`GET ${DEMO_WS} HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n`));
      c.on("error", () => {});
      c.on("close", resolve);
      c.resume();
    });
  }
  await new Promise((r) => setTimeout(r, 100));
  const v = await open(DEMO_WS, at);
  v.ws.close();
});

test("the shipped recording's snapshots come gzipped in binary frames, the same bytes to every viewer", async () => {
  const { base: at } = await startHub({ recording: SHIPPED, maxClients: 10, tickMs: 100 });
  const a = await open(DEMO_WS, at);
  const b = await open(DEMO_WS, at);
  await new Promise((r) => setTimeout(r, 600));
  a.ws.close();
  b.ws.close();
  const binary = a.ws.frames.filter((f) => f.binary);
  assert.ok(binary.length >= 3, "snapshots are binary");
  assert.ok(a.ws.frames.every((f) => f.binary || f.bytes < 1024), "only small messages go as text");
  const plain = JSON.stringify(a.messages.find((m) => m.type === "snapshot"));
  assert.ok(binary[0].bytes < plain.length / 3, `${binary[0].bytes} bytes for ${plain.length} of JSON`);
  // both viewers got the same snapshots, read back to the same JSON
  const snaps = (v) => v.messages.filter((m) => m.type === "snapshot").map((m) => m.data.demo.t);
  assert.ok(snaps(b).some((t) => snaps(a).includes(t)));
});

test("a message is made once for every viewer: a snapshot is gzipped once, a small update stays text", () => {
  const big = { type: "snapshot", data: { rows: Array.from({ length: 200 }, (_, i) => ({ round: i, loss: 0.5 })) } };
  const zipped = frame(big);
  assert.ok(Buffer.isBuffer(zipped) && zipped.length < JSON.stringify(big).length / 4, String(zipped.length));
  assert.deepEqual(JSON.parse(gunzipSync(zipped)), big);
  assert.equal(frame({ type: "update", data: [{ sender: "a" }] }), '{"type":"update","data":[{"sender":"a"}]}');
});

test("the viewer's address: X-Forwarded-For only from a listed proxy, and an IPv6 host counts by its /64", () => {
  const req = (remoteAddress, xff) => ({ headers: xff ? { "x-forwarded-for": xff } : {}, socket: { remoteAddress } });
  const proxies = trustedProxies("127.0.0.1, 172.16.0.0/12, ::1");
  assert.equal(clientAddress(req("127.0.0.1", "6.6.6.6, 203.0.113.7"), proxies), "203.0.113.7");
  assert.equal(clientAddress(req("::ffff:172.18.0.1", "203.0.113.7, 172.18.0.5"), proxies), "203.0.113.7", "a chain of trusted proxies");
  assert.equal(clientAddress(req("127.0.0.1"), proxies), "127.0.0.1", "a proxy that sent no header");
  // a peer that is not a listed proxy is never believed, whatever it claims
  assert.equal(clientAddress(req("198.51.100.9", "203.0.113.7"), proxies), "198.51.100.9");
  assert.equal(clientAddress(req("127.0.0.1", "6.6.6.6, 203.0.113.7"), null), "127.0.0.1", "no proxies listed");
  // the proxy's own entry may carry a port: it is still the client's address
  assert.equal(clientAddress(req("127.0.0.1", "6.6.6.6, 203.0.113.7:5555"), proxies), "203.0.113.7");
  assert.equal(clientAddress(req("127.0.0.1", "6.6.6.6, [2001:db8:1:2::1]:443"), proxies), "2001:db8:1:2::/64");
  assert.equal(clientAddress(req("127.0.0.1", "6.6.6.6, [2001:db8:1:2::1]"), proxies), "2001:db8:1:2::/64");
  assert.equal(clientAddress(req("::ffff:172.18.0.1", "6.6.6.6, 203.0.113.7:80, 172.18.0.5:8080"), proxies), "203.0.113.7");
  // an entry that is not an address where the client's should be: count the request by its peer, never by
  // an entry further left (that one the client wrote itself)
  for (const xff of ["6.6.6.6, unknown", "6.6.6.6, ", "6.6.6.6,,", "6.6.6.6, 203.0.113.7:x", "6.6.6.6, 999.1.1.1",
    "6.6.6.6, _hidden", "6.6.6.6, 203.0.113.7 extra", "6.6.6.6, unknown, 172.18.0.5"]) {
    assert.equal(clientAddress(req("127.0.0.1", xff), proxies), "127.0.0.1", JSON.stringify(xff));
  }
  // IPv6: one /64 is one address; IPv4 on a dual-stack socket is IPv4
  assert.equal(addressKey("2001:db8:1:2:aaaa::1"), "2001:db8:1:2::/64");
  assert.equal(addressKey("2001:db8:1:2:bbbb:cccc:dddd:eeee"), "2001:db8:1:2::/64");
  assert.equal(addressKey("2001:db8::1"), "2001:db8:0:0::/64");
  assert.equal(addressKey("::1"), "0:0:0:0::/64");
  assert.equal(addressKey("fe80::1%en0"), "fe80:0:0:0::/64");
  assert.equal(addressKey("::ffff:203.0.113.7"), "203.0.113.7");
  for (const bad of ["not-an-ip", "10.0.0.0/33", "10.0.0.1/8/1", "::1/129"]) {
    assert.throws(() => trustedProxies(bad), /DEMO_TRUSTED_PROXIES/, bad);
  }
  assert.equal(trustedProxies(""), null);
});

test("X-Forwarded-For from a viewer that is not a listed proxy cannot spread one client over many addresses", async () => {
  const { base: at } = await startHub({ maxClients: 50, maxPerAddress: 2, proxies: trustedProxies("10.9.9.9") });
  const spoof = (n) => open(DEMO_WS, at, { headers: { "x-forwarded-for": `203.0.113.${n}` } });
  const mine = [await spoof(1), await spoof(2)];
  await assert.rejects(spoof(3), /429/, "the header is ignored: all three are 127.0.0.1");
  for (const m of mine) m.ws.close();
});

test("an address that keeps reconnecting is refused once it has opened its viewers for the minute", async () => {
  const { base: at } = await startHub({ maxClients: 50, maxPerAddress: 10, maxConnectsPerMinute: 3 });
  for (let i = 0; i < 3; i++) {
    const v = await open(DEMO_WS, at);
    v.ws.close();
    await new Promise((r) => v.ws.once("close", r));
  }
  await assert.rejects(open(DEMO_WS, at), /429/, "a fourth new viewer in the minute");
});

test("a viewer that stops answering pings is dropped, and one that answers stays", async () => {
  const { base: at, hub } = await startHub({ maxClients: 10, heartbeatMs: 100 });
  const healthy = await open(DEMO_WS, at); // the ws client answers pings by itself
  const silent = await rawViewer(at); // reads, but never sends a pong
  await until(() => hub.wss.clients.size === 2, 1000, "both connected");
  await until(() => hub.wss.clients.size === 1, 2000, "the silent viewer dropped");
  await new Promise((r) => setTimeout(r, 400));
  assert.equal(healthy.ws.readyState, WebSocket.OPEN, "the healthy viewer is still watching after several pings");
  healthy.ws.close();
  silent.destroy();
});

test("a viewer that stops reading is skipped, then dropped: its buffer cannot grow without bound", async () => {
  // the shipped recording (snapshots of tens of KB) sent every 20 ms fills a paused socket quickly
  const { base: at, hub } = await startHub({ recording: SHIPPED, maxClients: 10, tickMs: 20, heartbeatMs: 60000,
    maxBufferedBytes: 64 * 1024, slowMs: 300 });
  const stalled = await rawViewer(at, { read: false });
  await until(() => hub.wss.clients.size === 1, 1000, "connected");
  let peak = 0;
  const watch = setInterval(() => {
    for (const ws of hub.wss.clients) peak = Math.max(peak, ws.bufferedAmount);
  }, 5);
  try {
    await until(() => hub.wss.clients.size === 0, 15000, "the stalled viewer dropped");
    assert.ok(peak < 64 * 1024 + 200 * 1024, `buffered at most one message past the limit (peak ${peak})`);
  } finally {
    clearInterval(watch); // a regression fails here instead of leaving a paused socket that keeps the runner alive
    stalled.destroy();
    hub.close();
  }
});

test("with an allowed origin set, other pages cannot show the stream", async () => {
  const { base: at } = await startHub({ maxClients: 10, allowedOrigin: "https://demo.example.org" });
  await assert.rejects(open(DEMO_WS, at, { origin: "https://elsewhere.example" }), /403/);
  await assert.rejects(open(DEMO_WS, at), /403/, "no origin at all");
  const ok = await open(DEMO_WS, at, { origin: "https://demo.example.org" });
  ok.ws.close();
});

test("a limit that is not a positive whole number stops the hub from starting instead of being lifted", () => {
  assert.equal(positiveInt("X", undefined, 7), 7);
  assert.equal(positiveInt("X", "", 7), 7);
  assert.equal(positiveInt("X", "12", 7), 12);
  for (const bad of ["abc", "0", "-3", "1.5", "NaN"]) assert.throws(() => positiveInt("X", bad, 7), /X must be a positive whole number/);
  process.env.DEMO_MAX_CLIENTS = "abc";
  try {
    assert.throws(() => startDemoHub({ dist, recording: recordingFile }), /DEMO_MAX_CLIENTS/);
  } finally {
    delete process.env.DEMO_MAX_CLIENTS;
  }
});

test("one hostile client cannot take the hub down: a malformed path gets a 400, an oversized frame closes only that socket", async () => {
  assert.equal((await fetch(`http://${base}/%E0%A4%A`)).status, 400);
  const raw = (target) => new Promise((resolve) => {
    const c = net.connect(Number(base.split(":")[1]), "127.0.0.1", () => c.write(`GET ${target} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n`));
    let out = "";
    c.on("data", (d) => (out += d));
    c.on("close", () => resolve(out.split(" ")[1]));
  });
  for (const target of ["//", "///", "//a:b"]) assert.equal(await raw(target), "200", target);
  const { ws } = await open(DEMO_WS);
  const closed = new Promise((resolve) => ws.once("close", resolve));
  ws.send("x".repeat(4096));
  await closed;
  assert.equal((await fetch(`http://${base}/demo`)).status, 200, "the hub still answers");
  const again = await open(DEMO_WS);
  again.ws.close();
});
