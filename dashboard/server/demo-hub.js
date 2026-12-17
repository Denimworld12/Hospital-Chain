// MedChain demo hub: an always-on, public, read-only hub for anyone to watch, with no real network behind it.
// It serves the same UI as a hub, and on /demo/ws it streams a simulated network: a recorded run on public data
// (server/demo.js, from server/demo-recording.json) played on a loop. It has no Postgres, no directory, no
// hospital nodes and no accounts, so there is nothing to sign in to and nothing to control:
//   - /demo/ws is the only WebSocket, and it is public (it only ever carries the recording);
//   - every /api route answers 403, except /api/auth/me, which says this is a demo hub (the UI then sends
//     /signin and /app to /demo);
//   - nothing it serves comes from patient data, and it reads no configuration with a secret in it.
// A real hub (server/index.js) never serves /demo/ws: its /demo page needs this process.
//
//   node server/demo-hub.js        (docker compose -f deploy/demo-hub.yml up -d --build: the README's one command)
//
// It is open to anyone, so no one client may hold it: at most DEMO_MAX_PER_ADDRESS viewers per client address
// (behind a trusted reverse proxy, DEMO_TRUST_PROXY=1 reads the address the proxy appended to X-Forwarded-For),
// at most DEMO_MAX_CLIENTS in all; every viewer is pinged and dropped if it stops answering; a viewer that stops
// reading is skipped while its send buffer is over the limit and dropped if it stays there; and messages are
// compressed (permessage-deflate) when the browser offers it, about 5x less to send.
//
// Settings (environment; a value that is not a positive whole number is refused at start): PORT (8080),
// DASHBOARD_DIST (../dist), DEMO_RECORDING (./demo-recording.json), DEMO_HOLD_S (12: seconds the finished run
// stays up before the loop restarts), DEMO_MAX_CLIENTS (200), DEMO_MAX_PER_ADDRESS (4), DEMO_TRUST_PROXY (unset),
// DEMO_ALLOWED_ORIGIN (unset: any page may show the stream; set, e.g. https://demo.example.org, only that one),
// DEMO_HEARTBEAT_MS (30000), DEMO_MAX_BUFFERED_BYTES (524288), DEMO_SLOW_MS (10000: how long a viewer may stay
// over the buffer limit), SNAPSHOT_INTERVAL_MS (1000), UPDATES_INTERVAL_MS (250).

import http from "node:http";
import fs from "node:fs";
import { fileURLToPath } from "node:url";
import { WebSocketServer } from "ws";
import { DemoLoop } from "./demo.js";
import { parseUrl, send, serveStatic } from "./static.js";

export const DEMO_WS = "/demo/ws";

// The answer to every request but the static files and /demo/ws.
export function demoApi(method, pathname) {
  if (pathname === "/api/auth/me" && method === "GET") {
    return { status: 200, body: { authenticated: false, username: null, account_exists: false, demo_hub: true } };
  }
  return { status: 403, body: { detail: "This is a read-only demo hub: it has no accounts and nothing to control." } };
}

// A setting that must be a positive whole number: `fallback` when unset or empty, an error when it is anything else
// (a typo must not silently lift a limit: `size >= NaN` is never true).
export function positiveInt(name, value, fallback) {
  if (value === undefined || value === null || value === "") return fallback;
  const n = Number(value);
  if (!Number.isInteger(n) || n <= 0) throw new Error(`${name} must be a positive whole number, not ${JSON.stringify(value)}`);
  return n;
}

// The viewer's address: the TCP peer, or, behind a trusted proxy, the last address in X-Forwarded-For (the one
// the proxy itself appended; anything before it is whatever the client claimed).
export function clientAddress(req, trustProxy) {
  if (trustProxy) {
    const forwarded = String(req.headers["x-forwarded-for"] || "").split(",").map((a) => a.trim()).filter(Boolean);
    if (forwarded.length) return forwarded[forwarded.length - 1];
  }
  return req.socket.remoteAddress || "unknown";
}

const env = process.env;

export function startDemoHub({
  port = positiveInt("PORT", env.PORT, 8080),
  dist = env.DASHBOARD_DIST || fileURLToPath(new URL("../dist", import.meta.url)),
  recording = env.DEMO_RECORDING || fileURLToPath(new URL("./demo-recording.json", import.meta.url)),
  holdS = positiveInt("DEMO_HOLD_S", env.DEMO_HOLD_S, 12),
  maxClients = positiveInt("DEMO_MAX_CLIENTS", env.DEMO_MAX_CLIENTS, 200),
  maxPerAddress = positiveInt("DEMO_MAX_PER_ADDRESS", env.DEMO_MAX_PER_ADDRESS, 4),
  trustProxy = env.DEMO_TRUST_PROXY === "1",
  allowedOrigin = env.DEMO_ALLOWED_ORIGIN || null,
  heartbeatMs = positiveInt("DEMO_HEARTBEAT_MS", env.DEMO_HEARTBEAT_MS, 30000),
  maxBufferedBytes = positiveInt("DEMO_MAX_BUFFERED_BYTES", env.DEMO_MAX_BUFFERED_BYTES, 512 * 1024),
  slowMs = positiveInt("DEMO_SLOW_MS", env.DEMO_SLOW_MS, 10000),
  tickMs = positiveInt("SNAPSHOT_INTERVAL_MS", env.SNAPSHOT_INTERVAL_MS, 1000),
  updatesMs = positiveInt("UPDATES_INTERVAL_MS", env.UPDATES_INTERVAL_MS, 250),
} = {}) {
  const loop = new DemoLoop(JSON.parse(fs.readFileSync(recording, "utf8")), { holdS });
  const started = Date.now();
  const elapsed = () => Date.now() - started;

  const server = http.createServer((req, res) => {
    const url = parseUrl(req);
    if (!url) return send(res, 400, { detail: "bad request" });
    if (url.pathname === "/healthz") return send(res, 200, { status: "ok", demo_hub: true });
    if (url.pathname.startsWith("/api/")) {
      const out = demoApi(req.method, url.pathname);
      return send(res, out.status, out.body);
    }
    if (req.method !== "GET" && req.method !== "HEAD") return send(res, 405, { detail: "method not allowed" });
    return serveStatic(dist, req, res);
  });

  // permessage-deflate at a light level, without keeping a compression window per viewer between messages
  const wss = new WebSocketServer({
    noServer: true,
    maxPayload: 1024,
    perMessageDeflate: { zlibDeflateOptions: { level: 1 }, serverNoContextTakeover: true, clientNoContextTakeover: true, threshold: 1024 },
  });
  const perAddress = new Map();
  const refuse = (socket, status) => socket.end(`HTTP/1.1 ${status}\r\nConnection: close\r\n\r\n`);
  server.on("upgrade", (req, socket, head) => {
    socket.on("error", () => {});
    if (parseUrl(req)?.pathname !== DEMO_WS) return refuse(socket, "404 Not Found");
    if (allowedOrigin && req.headers.origin !== allowedOrigin) return refuse(socket, "403 Forbidden");
    const address = clientAddress(req, trustProxy);
    if ((perAddress.get(address) || 0) >= maxPerAddress) return refuse(socket, "429 Too Many Requests");
    if (wss.clients.size >= maxClients) return refuse(socket, "503 Service Unavailable");
    perAddress.set(address, (perAddress.get(address) || 0) + 1);
    wss.handleUpgrade(req, socket, head, (ws) => {
      ws.alive = true;
      ws.slowSince = null;
      ws.on("pong", () => (ws.alive = true));
      ws.on("close", () => {
        const left = (perAddress.get(address) || 1) - 1;
        if (left > 0) perAddress.set(address, left);
        else perAddress.delete(address);
      });
      ws.on("error", () => {}); // an oversized frame is reported as an error: the socket is closed, the hub carries on
      ws.on("message", () => {}); // viewers have nothing to say: anything sent is dropped
      ws.send(JSON.stringify({ type: "snapshot", data: loop.snapshotAt(elapsed()) }));
    });
  });
  // A viewer that is not reading (its send buffer over the limit) is skipped, and dropped once it has been for slowMs.
  const broadcast = (msg) => {
    const now = Date.now();
    for (const ws of wss.clients) {
      if (ws.readyState !== ws.OPEN) continue;
      if (ws.bufferedAmount > maxBufferedBytes) {
        ws.slowSince ??= now;
        if (now - ws.slowSince >= slowMs) ws.terminate();
        continue;
      }
      ws.slowSince = null;
      ws.send(msg);
    }
  };

  const timers = [
    setInterval(() => wss.clients.size && broadcast(JSON.stringify({ type: "snapshot", data: loop.snapshotAt(elapsed()) })), tickMs),
    // heartbeat: a viewer that did not answer the last ping (a dead connection, a stalled client) is dropped
    setInterval(() => {
      for (const ws of wss.clients) {
        if (!ws.alive) {
          ws.terminate();
          continue;
        }
        ws.alive = false;
        ws.ping();
      }
    }, heartbeatMs),
  ];
  let sentUpTo = elapsed();
  timers.push(setInterval(() => {
    const now = elapsed();
    const rows = loop.updatesBetween(sentUpTo, now);
    sentUpTo = now;
    if (rows.length && wss.clients.size) broadcast(JSON.stringify({ type: "update", data: rows }));
  }, updatesMs));

  server.listen(port, () => console.log(`medchain demo hub (read-only, recorded network) on :${port}`));
  return {
    server,
    wss,
    close: () => {
      timers.forEach(clearInterval);
      for (const ws of wss.clients) ws.terminate();
      server.close();
    },
  };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) startDemoHub();
