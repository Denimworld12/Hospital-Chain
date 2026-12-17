// node --test: the demo hub (server/demo-hub.js, server/demo.js): a recorded network on a loop, public and
// read-only. The loop is driven with explicit times; the hub runs for real on a free port, with no Postgres.

import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import WebSocket from "ws";
import { DemoLoop } from "./demo.js";
import { DEMO_WS, demoApi, startDemoHub } from "./demo-hub.js";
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
    ["POST", "/api/round/start"], ["POST", "/api/assess"], ["GET", "/api/admin/join-codes"], ["POST", "/api/auth/me"]]) {
    assert.equal(demoApi(method, route).status, 403, `${method} ${route}`);
  }
});

let hub;
let base;
let dist;
let recordingFile;

before(async () => {
  dist = fs.mkdtempSync(path.join(os.tmpdir(), "medchain-demo-dist-"));
  fs.writeFileSync(path.join(dist, "index.html"), "<!doctype html>");
  recordingFile = path.join(dist, "..", `${path.basename(dist)}-recording.json`);
  fs.writeFileSync(recordingFile, JSON.stringify(recording));
  const port = await new Promise((resolve) => {
    const s = net.createServer().listen(0, "127.0.0.1", () => {
      const p = s.address().port;
      s.close(() => resolve(p));
    });
  });
  base = `127.0.0.1:${port}`;
  hub = startDemoHub({ port, dist, recording: recordingFile, holdS: 1, maxClients: 2, tickMs: 100, updatesMs: 50 });
  await new Promise((resolve) => hub.server.once("listening", resolve));
});

after(() => {
  hub?.close();
  fs.rmSync(dist, { recursive: true, force: true });
  fs.rmSync(recordingFile, { force: true });
});

const open = (route) => new Promise((resolve, reject) => {
  const ws = new WebSocket(`ws://${base}${route}`);
  const messages = [];
  ws.on("message", (raw) => messages.push(JSON.parse(String(raw))));
  ws.once("open", () => resolve({ ws, messages }));
  ws.once("unexpected-response", (_req, res) => reject(new Error(String(res.statusCode))));
  ws.once("error", reject);
});

test("anyone can watch the demo stream, with no session: snapshots and sends of the recorded network", async () => {
  const { ws, messages } = await open(DEMO_WS);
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
  await assert.rejects(open("/ws"), /503/, "no hub snapshot stream here: only /demo/ws");
  const a = await open(DEMO_WS);
  const b = await open(DEMO_WS);
  await assert.rejects(open(DEMO_WS), /503/, "a third viewer waits for a free place");
  a.ws.close();
  b.ws.close();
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
