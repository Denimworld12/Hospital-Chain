// node --test: the real server (server/index.js) as a child process, with no session: every page of the UI
// (the public ones, and /app/*, whose gate is in the browser) loads index.html, while /api and /ws refuse.
// No Postgres is needed: a request without a session cookie is refused before any query.

import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const INDEX = '<!doctype html><div id="root"></div>';
let server;
let base;
let dist;

const freePort = () => new Promise((resolve, reject) => {
  const s = net.createServer().listen(0, "127.0.0.1", () => {
    const { port } = s.address();
    s.close(() => resolve(port));
  }).on("error", reject);
});

async function startServer(extraEnv = {}) {
  const port = await freePort();
  const url = `http://127.0.0.1:${port}`;
  const child = spawn(process.execPath, [fileURLToPath(new URL("./index.js", import.meta.url))], {
    env: { ...process.env, PORT: String(port), DASHBOARD_DIST: dist, DATABASE_URL: "postgres://nobody@127.0.0.1:1/none", ...extraEnv },
    stdio: ["ignore", "pipe", "pipe"],
  });
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(`${url}/healthz`)).ok) return { child, url };
    } catch {
      /* not listening yet */
    }
    await new Promise((r) => setTimeout(r, 50));
  }
  child.kill();
  throw new Error("the dashboard server did not start");
}

before(async () => {
  dist = fs.mkdtempSync(path.join(os.tmpdir(), "medchain-dist-"));
  fs.writeFileSync(path.join(dist, "index.html"), INDEX);
  fs.mkdirSync(path.join(dist, "assets"));
  fs.writeFileSync(path.join(dist, "assets", "app.js"), "console.log(1)");
  ({ child: server, url: base } = await startServer());
});

after(() => {
  server?.kill();
  fs.rmSync(dist, { recursive: true, force: true });
});

test("every page of the UI, public or under /app, loads index.html without a session", async () => {
  for (const page of ["/", "/how-it-works", "/join", "/signin", "/demo", "/demo/training", "/app", "/app/nodes", "/app/join-codes", "/app/nope", "/anything"]) {
    const res = await fetch(`${base}${page}`);
    assert.equal(res.status, 200, page);
    assert.equal(await res.text(), INDEX, page);
    assert.equal(res.headers.get("cache-control"), "no-store", page);
  }
  const asset = await fetch(`${base}/assets/app.js`);
  assert.equal(asset.status, 200);
  assert.equal(await asset.text(), "console.log(1)");
});

test("without a session every /api route is refused, whatever page the browser is on", async () => {
  for (const [method, route] of [["GET", "/api/snapshot"], ["GET", "/api/model"], ["GET", "/api/runs"], ["POST", "/api/round/start"],
    ["GET", "/api/activity"], ["GET", "/api/activity/log.csv"], ["GET", "/api/settings"],
    ["GET", "/api/admin/join-codes"], ["POST", "/api/admin/join-codes"], ["GET", "/api/app"]]) {
    const res = await fetch(`${base}${route}`, { method, headers: { Referer: `${base}/app/nodes` } });
    assert.equal(res.status, 401, `${method} ${route}`);
  }
});

const upgrade = (wsPath) => new Promise((resolve, reject) => {
  const socket = net.connect(Number(new URL(base).port), "127.0.0.1", () => {
    socket.write(`GET ${wsPath} HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n`
      + "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n");
  });
  let data = "";
  socket.on("data", (d) => (data += d));
  socket.on("end", () => resolve(data.split("\r\n")[0]));
  socket.on("error", reject);
});

test("a real hub has no public demo stream: only a demo hub (server/demo-hub.js) serves /demo/ws", async () => {
  assert.equal(await upgrade("/demo/ws"), "HTTP/1.1 401 Unauthorized");
});

test("without a session the snapshot WebSocket is refused", async () => {
  const status = await new Promise((resolve, reject) => {
    const socket = net.connect(Number(new URL(base).port), "127.0.0.1", () => {
      socket.write("GET /ws HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
        + "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n");
    });
    let data = "";
    socket.on("data", (d) => (data += d));
    socket.on("end", () => resolve(data.split("\r\n")[0]));
    socket.on("error", reject);
  });
  assert.equal(status, "HTTP/1.1 401 Unauthorized");
});

test("the public guide may ask whether the hub's release has native downloads: off unless NATIVE_BUNDLES says so, with no session", async () => {
  const off = await fetch(`${base}/api/install-info`);
  assert.equal(off.status, 200);
  assert.deepEqual(await off.json(), { native: false, version: "v1.2.0" });
  for (const [value, native] of [["1", true], ["true", true], ["0", false], ["no", false]]) {
    const { child, url } = await startServer({ NATIVE_BUNDLES: value, INSTALLER_VERSION: "v1.2.0" });
    try {
      assert.deepEqual(await (await fetch(`${url}/api/install-info`)).json(), { native, version: "v1.2.0" }, value);
    } finally {
      child.kill();
    }
  }
});

test("the install info says nothing else and takes no writes", async () => {
  const post = await fetch(`${base}/api/install-info`, { method: "POST", headers: { Referer: `${base}/join` } });
  assert.equal(post.status, 401, "anything but the GET still needs a session");
});
