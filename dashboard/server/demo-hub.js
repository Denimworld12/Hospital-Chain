// MedChain demo hub: an always-on, public, read-only hub for anyone to watch, with no real network behind it.
// It serves the same UI as a hub, and on /demo/ws it streams a simulated network: a recorded run on public data
// (server/demo.js, from server/demo-recording.json) played on a loop. It has no Postgres, no directory, no
// hospital nodes and no accounts, so there is nothing to sign in to and nothing to control:
//   - /demo/ws is the only WebSocket, and it is public (it only ever carries the recording);
//   - every /api route answers 403, except /api/auth/me, which says this is a demo hub;
//   - its page (index.html) carries data-hub="demo" on <html>, so the public pages know without a call: the landing
//     page offers no sign-in, and /signin and /app say this is the public demo, with no accounts (src/hub.js);
//   - nothing it serves comes from patient data, and it reads no configuration with a secret in it.
// A real hub (server/index.js) never serves /demo/ws: its /demo page needs this process.
//
//   node server/demo-hub.js        (docker compose -f deploy/demo-hub.yml up -d --build: the README's one command)
//
// It is open to anyone, so no one client may hold it: at most DEMO_MAX_PER_ADDRESS viewers per client address
// (an IPv6 address counts by its /64; behind a reverse proxy listed in DEMO_TRUSTED_PROXIES, the address that proxy
// put in X-Forwarded-For), at most DEMO_MAX_CONNECTS_PER_MINUTE new viewers per address a minute, and at most
// DEMO_MAX_CLIENTS in all; every viewer is pinged and dropped if it stops answering; and a viewer that stops
// reading is skipped while its send buffer is over the limit and dropped if it stays there.
//
// Every viewer gets the same messages, so each is made once for all of them: a large one (a snapshot) is gzipped
// once and sent as a binary frame (the page unzips it: src/demoState.js), about 5x less to send. There is no
// permessage-deflate: it keeps a zlib stream per viewer (about 0.85 MB each, measured: 200 viewers took the hub from
// 69 MB to 238 MB), where one shared gzip costs nothing per viewer.
//
// Settings (environment; a value that is not a positive whole number is refused at start): PORT (8080),
// DASHBOARD_DIST (../dist), DEMO_RECORDING (./demo-recording.json), DEMO_HOLD_S (12: seconds the finished run
// stays up before the loop restarts), DEMO_MAX_CLIENTS (200), DEMO_MAX_PER_ADDRESS (16),
// DEMO_MAX_CONNECTS_PER_MINUTE (30), DEMO_TRUSTED_PROXIES (unset: comma-separated addresses or CIDR ranges of the
// reverse proxies in front; unset, X-Forwarded-For is never read), DEMO_ALLOWED_ORIGIN (unset: any page may show
// the stream; set, e.g. https://demo.example.org, only that one), DEMO_HEARTBEAT_MS (30000),
// DEMO_MAX_BUFFERED_BYTES (524288), DEMO_SLOW_MS (10000: how long a viewer may stay over the buffer limit),
// SNAPSHOT_INTERVAL_MS (1000), UPDATES_INTERVAL_MS (250).

import http from "node:http";
import fs from "node:fs";
import { BlockList, isIP, isIPv4, isIPv6 } from "node:net";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";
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

// "::ffff:203.0.113.7" (an IPv4 peer on a dual-stack socket) is 203.0.113.7; a zone ("fe80::1%en0") is dropped.
const plainIp = (ip) => {
  const bare = String(ip || "").trim().split("%")[0];
  const mapped = /^::ffff:(\d+\.\d+\.\d+\.\d+)$/i.exec(bare);
  return mapped ? mapped[1] : bare;
};
const ipType = (ip) => (isIPv4(ip) ? "ipv4" : isIPv6(ip) ? "ipv6" : null);

// DEMO_TRUSTED_PROXIES: the reverse proxies whose X-Forwarded-For is believed, as comma-separated addresses or CIDR
// ranges ("10.0.0.5, 172.16.0.0/12"). Unset: none (null). Anything that is not an address or a range is refused.
export function trustedProxies(list) {
  const entries = String(list || "").split(",").map((e) => e.trim()).filter(Boolean);
  if (!entries.length) return null;
  const proxies = new BlockList();
  for (const entry of entries) {
    const [ip, bits, extra] = entry.split("/");
    const type = ipType(ip);
    const max = type === "ipv4" ? 32 : 128;
    if (!type || extra !== undefined || (bits !== undefined && !(/^\d+$/.test(bits) && Number(bits) <= max))) {
      throw new Error(`DEMO_TRUSTED_PROXIES: ${JSON.stringify(entry)} is not an address or a CIDR range`);
    }
    if (bits === undefined) proxies.addAddress(ip, type);
    else proxies.addSubnet(ip, Number(bits), type);
  }
  return proxies;
}

const listed = (proxies, ip) => Boolean(proxies && ipType(ip) && proxies.check(ip, ipType(ip)));

// The address a viewer counts against: an IPv4 address, or an IPv6 address's /64 (one host usually has a whole /64).
export function addressKey(ip) {
  const plain = plainIp(ip);
  if (!isIPv6(plain)) return plain || "unknown";
  const [head, tail] = plain.split("::");
  const groups = (part) => (part ? part.split(":") : []);
  const width = (gs) => gs.reduce((n, g) => n + (g.includes(".") ? 2 : 1), 0);
  const all = tail === undefined ? groups(head)
    : [...groups(head), ...Array(8 - width(groups(head)) - width(groups(tail))).fill("0"), ...groups(tail)];
  return `${all.slice(0, 4).map((g) => parseInt(g, 16).toString(16)).join(":")}::/64`;
}

// An X-Forwarded-For entry as an address: some proxies append a port ("203.0.113.7:5555", "[2001:db8::1]:443").
// Anything else that is not an IP address ("unknown", an obfuscated name, an empty entry) comes back as it is,
// and isIP() then rejects it.
const forwardedIp = (entry) => {
  const s = entry.trim();
  const m = /^\[([^\]]+)\](?::\d{1,5})?$/.exec(s) || /^(\d{1,3}(?:\.\d{1,3}){3}):\d{1,5}$/.exec(s);
  return plainIp(m ? m[1] : s);
};

// The viewer's address: the TCP peer; or, when the peer is a trusted proxy, the nearest address in X-Forwarded-For
// that is not one of the trusted proxies (each proxy appends the address it got the request from: anything to the
// left of that is whatever the client claimed). A peer that is not a trusted proxy is never believed. If that
// nearest entry is not an address, the request counts by its peer: never by an entry further left, which the
// client could have written itself (fail closed: at worst every such viewer shares the proxy's places).
export function clientAddress(req, proxies) {
  const peer = plainIp(req.socket.remoteAddress);
  if (!listed(proxies, peer)) return addressKey(peer);
  const header = req.headers["x-forwarded-for"];
  const forwarded = String(Array.isArray(header) ? header.join(",") : header || "").split(",").map(forwardedIp);
  if (forwarded.length === 1 && forwarded[0] === "") return addressKey(peer); // no header: the proxy itself
  while (forwarded.length && isIP(forwarded.at(-1)) && listed(proxies, forwarded.at(-1))) forwarded.pop();
  const nearest = forwarded.at(-1);
  return addressKey(nearest && isIP(nearest) ? nearest : peer);
}

// A loopback or private address: with no trusted proxy set, viewers all arriving from one of these is a proxy in front.
const PRIVATE = new BlockList();
for (const [ip, bits, type] of [["127.0.0.0", 8, "ipv4"], ["10.0.0.0", 8, "ipv4"], ["172.16.0.0", 12, "ipv4"],
  ["192.168.0.0", 16, "ipv4"], ["::1", 128, "ipv6"], ["fc00::", 7, "ipv6"]]) PRIVATE.addSubnet(ip, bits, type);

// The demo hub's page: the UI's index.html, marked as a demo hub's (src/hub.js reads the mark).
export const markDemoPage = (html) => html.replace(/<html(?=[\s>])/i, '<html data-hub="demo"');

// One message for every viewer, made once: JSON text when it is small, else gzipped JSON in a binary frame.
export function frame(msg) {
  const text = JSON.stringify(msg);
  return text.length < 1024 ? text : gzipSync(text);
}

const env = process.env;

export function startDemoHub({
  port = positiveInt("PORT", env.PORT, 8080),
  dist = env.DASHBOARD_DIST || fileURLToPath(new URL("../dist", import.meta.url)),
  recording = env.DEMO_RECORDING || fileURLToPath(new URL("./demo-recording.json", import.meta.url)),
  holdS = positiveInt("DEMO_HOLD_S", env.DEMO_HOLD_S, 12),
  maxClients = positiveInt("DEMO_MAX_CLIENTS", env.DEMO_MAX_CLIENTS, 200),
  maxPerAddress = positiveInt("DEMO_MAX_PER_ADDRESS", env.DEMO_MAX_PER_ADDRESS, 16),
  maxConnectsPerMinute = positiveInt("DEMO_MAX_CONNECTS_PER_MINUTE", env.DEMO_MAX_CONNECTS_PER_MINUTE, 30),
  proxies = trustedProxies(env.DEMO_TRUSTED_PROXIES),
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
    return serveStatic(dist, req, res, { page: markDemoPage });
  });

  // The latest snapshot, made (and gzipped) once a tick: a new viewer gets this one instead of its own.
  let latest = null;
  const snapshotFrame = (fresh = false) => {
    const at = elapsed();
    if (fresh || !latest || at - latest.at >= tickMs) latest = { at, data: frame({ type: "snapshot", data: loop.snapshotAt(at) }) };
    return latest.data;
  };

  const wss = new WebSocketServer({ noServer: true, maxPayload: 1024, perMessageDeflate: false });
  const perAddress = new Map();
  const connects = new Map(); // new viewers per address in the current minute (cleared every minute)
  let warned = false;
  const refuse = (socket, status) => socket.end(`HTTP/1.1 ${status}\r\nConnection: close\r\n\r\n`);
  server.on("upgrade", (req, socket, head) => {
    socket.on("error", () => {});
    if (parseUrl(req)?.pathname !== DEMO_WS) return refuse(socket, "404 Not Found");
    if (allowedOrigin && req.headers.origin !== allowedOrigin) return refuse(socket, "403 Forbidden");
    const address = clientAddress(req, proxies);
    if ((perAddress.get(address) || 0) >= maxPerAddress || (connects.get(address) || 0) >= maxConnectsPerMinute) {
      const peer = plainIp(req.socket.remoteAddress); // the peer, not the key: an IPv6 key is a /64, not an address
      if (!proxies && !warned && ipType(peer) && PRIVATE.check(peer, ipType(peer))) {
        warned = true;
        console.warn(`demo hub: viewers from ${address} are being refused. If that is a reverse proxy in front of this hub, `
          + "list it in DEMO_TRUSTED_PROXIES so viewers count by their own address.");
      }
      return refuse(socket, "429 Too Many Requests");
    }
    if (wss.clients.size >= maxClients) return refuse(socket, "503 Service Unavailable");
    connects.set(address, (connects.get(address) || 0) + 1);
    perAddress.set(address, (perAddress.get(address) || 0) + 1);
    socket.once("close", () => {
      const left = (perAddress.get(address) || 1) - 1;
      if (left > 0) perAddress.set(address, left);
      else perAddress.delete(address);
    });
    wss.handleUpgrade(req, socket, head, (ws) => {
      ws.alive = true;
      ws.slowSince = null;
      ws.on("pong", () => (ws.alive = true));
      ws.on("error", () => {}); // an oversized frame is reported as an error: the socket is closed, the hub carries on
      ws.on("message", () => {}); // viewers have nothing to say: anything sent is dropped
      ws.send(snapshotFrame());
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
    setInterval(() => wss.clients.size && broadcast(snapshotFrame(true)), tickMs),
    setInterval(() => connects.clear(), 60000),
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
    if (rows.length && wss.clients.size) broadcast(frame({ type: "update", data: rows }));
  }, updatesMs));

  server.listen(port, () => console.log(`medchain demo hub (read-only, recorded network) on :${port}; viewers count by `
    + (proxies ? `the address in X-Forwarded-For from ${env.DEMO_TRUSTED_PROXIES || "the trusted proxies"}` : "their TCP address")));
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
