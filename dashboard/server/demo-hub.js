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
// Settings (environment): PORT (8080), DASHBOARD_DIST (../dist), DEMO_RECORDING (./demo-recording.json),
// DEMO_HOLD_S (12: seconds the finished run stays up before the loop restarts), DEMO_MAX_CLIENTS (200: viewers
// at once; more are refused until one leaves), SNAPSHOT_INTERVAL_MS (1000), UPDATES_INTERVAL_MS (250).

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

export function startDemoHub({
  port = Number(process.env.PORT || 8080),
  dist = process.env.DASHBOARD_DIST || fileURLToPath(new URL("../dist", import.meta.url)),
  recording = process.env.DEMO_RECORDING || fileURLToPath(new URL("./demo-recording.json", import.meta.url)),
  holdS = Number(process.env.DEMO_HOLD_S || 12),
  maxClients = Number(process.env.DEMO_MAX_CLIENTS || 200),
  tickMs = Number(process.env.SNAPSHOT_INTERVAL_MS || 1000),
  updatesMs = Number(process.env.UPDATES_INTERVAL_MS || 250),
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

  const wss = new WebSocketServer({ noServer: true, maxPayload: 1024 });
  server.on("upgrade", (req, socket, head) => {
    socket.on("error", () => {});
    if (parseUrl(req)?.pathname !== DEMO_WS || wss.clients.size >= maxClients) {
      socket.end("HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\n\r\n");
      return;
    }
    wss.handleUpgrade(req, socket, head, (ws) => {
      ws.on("error", () => {}); // an oversized frame is reported as an error: the socket is closed, the hub carries on
      ws.on("message", () => {}); // viewers have nothing to say: anything sent is dropped
      ws.send(JSON.stringify({ type: "snapshot", data: loop.snapshotAt(elapsed()) }));
    });
  });
  const broadcast = (msg) => {
    for (const ws of wss.clients) if (ws.readyState === ws.OPEN) ws.send(msg);
  };

  const timers = [
    setInterval(() => wss.clients.size && broadcast(JSON.stringify({ type: "snapshot", data: loop.snapshotAt(elapsed()) })), tickMs),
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
    close: () => {
      timers.forEach(clearInterval);
      for (const ws of wss.clients) ws.terminate();
      server.close();
    },
  };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) startDemoHub();
