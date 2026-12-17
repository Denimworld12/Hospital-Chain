// MedChain dashboard server: serves the built UI, pushes read-only snapshots of
// Postgres over a WebSocket (plus one "update" event per logged /update send),
// and relays the buttons (start / pause / resume / stop) to a
// hospital node as a one-shot request, with that node's own control token (server/control.js; never the hub's
// admin token, which only the directory sees). Training is coordinated peer-to-peer by
// the nodes; killing this process does not affect it. It also relays risk
// assessment requests to the hospital node the user picks (inference only; the
// patient inputs pass straight through and are not stored).
//
// The UI's pages (the public landing and sign-in pages, and the dashboard under /app) are static files
// anyone can load: every path that is not /api answers with index.html. Everything with data needs the
// admin's session (server/auth.js): the snapshot WebSocket, the buttons, the relay and the admin page's
// join codes (server/admin.js).

import http from "node:http";
import { fileURLToPath } from "node:url";
import pg from "pg";
import { WebSocketServer } from "ws";
import { buildSnapshot, latestUpdateId, STALE_AFTER_S, updatesSince } from "./snapshot.js";
import { Auth, sameOrigin, sessionCookie } from "./auth.js";
import { directoryAdmin } from "./admin.js";
import { callNode } from "./control.js";
import { CHAIN_MEMBERS_SQL, consensusModel, nodeStatus } from "./model.js";
import { prepareStart, relayTo } from "./relay.js";
import { listRuns } from "./runs.js";
import { send, serveStatic as serveFile } from "./static.js";

const PORT = Number(process.env.PORT || 8080);
const DIST = process.env.DASHBOARD_DIST || fileURLToPath(new URL("../dist", import.meta.url));
const TICK_MS = Number(process.env.SNAPSHOT_INTERVAL_MS || 1000);
const UPDATES_TICK_MS = Number(process.env.UPDATES_INTERVAL_MS || 250);
// the published install scripts (deploy/install/) the Join codes page links to, at their release tag
const INSTALLER_VERSION = process.env.INSTALLER_VERSION || "v1.1.0";
// true once that release carries the native node bundles (.github/workflows/bundles.yml): the page then leads with
// the native commands, otherwise with Docker
const NATIVE_BUNDLES = ["1", "true"].includes(String(process.env.NATIVE_BUNDLES || "").toLowerCase());

const pool = new pg.Pool({ connectionString: process.env.DATABASE_URL, max: 4 });
pool.on("error", (err) => console.warn("postgres pool error:", err.message));
const auth = new Auth(pool);
auth.init().catch((err) => console.warn("admin accounts not ready yet:", err.message));

async function readJson(req) {
  let raw = "";
  for await (const chunk of req) raw += chunk;
  try {
    return raw ? JSON.parse(raw) : {};
  } catch {
    return {};
  }
}

// Relay a button press to the alive chain members (server/relay.js decides which ones).
// (A hospital that left the chain has no neighbours to flood to, so it is skipped.)
// Start is refused while a chain member is stale, unless the organiser forces it (prepareStart). A forced start
// is logged here and carried to the nodes (forced_by, forced_past), whose audit log records it durably.
async function relay(action, body, user) {
  const { rows: nodes } = await pool.query(
    `SELECT node_id, display_name, url, neighbours, epoch, chain, in_chain,
            EXTRACT(EPOCH FROM (now() - last_heartbeat))::float AS seconds_since_heartbeat
       FROM nodes ORDER BY node_id`,
  );
  if (action === "start") {
    const prepared = prepareStart(nodes, STALE_AFTER_S, body, user);
    if (prepared.refused) return prepared.refused;
    body = prepared.body;
    if (body.forced) {
      console.warn(`start forced by ${user} past stale members:`, body.forced.stale.map((n) => n.node_id).join(", "));
    }
  }
  const rows = nodes.filter((n) => n.seconds_since_heartbeat != null && n.seconds_since_heartbeat < STALE_AFTER_S
    && n.in_chain !== false);
  return relayTo(action, body, rows, async (node, payload) => {
    const resp = await callNode(node, `/round/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(8000),
    });
    return { status: resp.status, data: await resp.json().catch(() => ({})) };
  });
}

// The consensus model card (server/model.js): every chain member's status (GET /model on a current node, only
// /status on an older one, which would send its weights with /model). Every member counts, a quiet one too (no
// heartbeat filter): a hospital that cannot be reached keeps the weights hidden, and the organiser takes a gone
// hospital out of the chain to end that. One hospital's final model is released and fetched only after every
// hospital in the chain finished the run at consensus, and kept per run.
const finals = new Map();
async function modelCard() {
  const { rows } = await pool.query(CHAIN_MEMBERS_SQL);
  const fetchJson = async (node, path, init = {}) => {
    const resp = await callNode(node, path, { ...init, signal: AbortSignal.timeout(8000) });
    if (!resp.ok) throw new Error(`answered ${resp.status}`);
    return resp.json();
  };
  const getFinal = async (node, runId) => {
    await fetchJson(node, "/model/release", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ run_id: runId }),
    });
    return fetchJson(node, "/model?weights=true");
  };
  return consensusModel(rows, (node) => nodeStatus(node, fetchJson), getFinal, finals);
}

const MAX_ASSESS_BYTES = 16 * 1024 * 1024;

async function readBody(req) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > MAX_ASSESS_BYTES) return null;
    chunks.push(chunk);
  }
  return Buffer.concat(chunks);
}

// Relay one risk assessment to the chosen alive node (or the first alive one).
async function relayAssess(req, res, subpath, wanted) {
  const body = await readBody(req);
  if (body === null) return send(res, 413, { detail: "Upload too large (16 MB max)." });
  const { rows } = await pool.query(
    `SELECT node_id, url FROM nodes WHERE last_heartbeat > now() - make_interval(secs => $1) ORDER BY node_id`,
    [STALE_AFTER_S],
  );
  const node = wanted ? rows.find((n) => n.node_id === wanted) : rows[0];
  if (!node) return send(res, 503, { detail: wanted ? `${wanted} is not alive.` : "No hospital node is alive." });
  try {
    const resp = await callNode(node, `/assess${subpath}`, {
      method: "POST",
      headers: { "Content-Type": req.headers["content-type"] || "application/json" },
      body,
      signal: AbortSignal.timeout(30000),
    });
    const headers = { "Content-Type": resp.headers.get("content-type") || "application/json", "Cache-Control": "no-store" };
    const disposition = resp.headers.get("content-disposition");
    if (disposition) headers["Content-Disposition"] = disposition;
    const data = Buffer.from(await resp.arrayBuffer());
    res.writeHead(resp.status, headers);
    return res.end(data);
  } catch (err) {
    return send(res, 502, { detail: `${node.node_id} unreachable: ${err.message}` });
  }
}

const serveStatic = (req, res) => serveFile(DIST, req, res);

// /api/auth/*: who is logged in (and whether the admin account exists), login and logout.
async function authRoute(req, res, action) {
  const cookie = (token, maxAge) => ({ "Set-Cookie": sessionCookie(token, { secure: !!req.socket.encrypted, maxAge }) });
  if (action === "me" && req.method === "GET") {
    const user = await auth.user(req);
    return send(res, 200, { authenticated: !!user, username: user, account_exists: !!user || (await auth.accountExists()) });
  }
  if (req.method !== "POST") return send(res, 405, { detail: "method not allowed" });
  if (action === "logout") {
    await auth.logout(req);
    return send(res, 200, { authenticated: false }, "application/json", cookie("", 0));
  }
  const body = await readJson(req);
  const out = action === "login" ? await auth.login(body.username, body.password, req.socket.remoteAddress)
    : { ok: false, status: 404, detail: "not found" };
  if (!out.ok) return send(res, out.status, { detail: out.detail });
  return send(res, 200, { authenticated: true, username: out.username }, "application/json", cookie(out.token));
}

// /api/admin/join-codes...: create, list and revoke join codes (the directory does the work).
async function adminRoute(req, res, url, user) {
  if (url.pathname === "/api/admin/join-codes" && req.method === "GET") {
    const out = await directoryAdmin("GET", "/join-codes");
    // what the install commands on the page fill in: where hospitals reach this hub's directory
    const hub = process.env.HUB_ADDRESS ? `${process.env.HUB_ADDRESS}:${process.env.HUB_DIRECTORY_PORT || 8100}` : null;
    return send(res, out.status, { ...out.body, install: { hub, version: INSTALLER_VERSION, native: NATIVE_BUNDLES } });
  }
  if (url.pathname === "/api/admin/join-codes" && req.method === "POST") {
    const body = await readJson(req);
    const ttl = Number.isInteger(body.ttl_minutes) ? body.ttl_minutes : undefined;
    const out = await directoryAdmin("POST", "/join-codes", {
      created_by: user, ttl_minutes: ttl, data_slice: typeof body.data_slice === "string" && body.data_slice ? body.data_slice : null,
    });
    return send(res, out.status, out.body);
  }
  // the organiser takes a hospital out on its behalf (its laptop is off or gone) and frees an enrolled one's name
  const m = url.pathname.match(/^\/api\/admin\/members\/([a-z0-9][a-z0-9_-]{0,63})\/remove$/);
  if (m && req.method === "POST") {
    const out = await directoryAdmin("POST", `/members/${m[1]}/remove`, { removed_by: user });
    return send(res, out.status, out.body);
  }
  const r = url.pathname.match(/^\/api\/admin\/join-codes\/([A-Z0-9]{4})\/revoke$/);
  if (r && req.method === "POST") {
    const out = await directoryAdmin("POST", `/join-codes/${r[1]}/revoke`, { revoked_by: user });
    return send(res, out.status, out.body);
  }
  return send(res, 404, { detail: "not found" });
}

const server = http.createServer(async (req, res) => {
  try {
    if (req.url === "/healthz") return send(res, 200, { status: "ok" });
    if (req.url.startsWith("/api/") && req.method !== "GET" && !sameOrigin(req)) {
      return send(res, 403, { detail: "cross-site request refused" });
    }
    const login = req.url.match(/^\/api\/auth\/(me|setup|login|logout)$/);
    if (login) return await authRoute(req, res, login[1]);
    if (req.url === "/api/install-info" && req.method === "GET") {
      return send(res, 200, { native: NATIVE_BUNDLES, version: INSTALLER_VERSION });
    }
    if (!req.url.startsWith("/api/")) return serveStatic(req, res);
    const user = await auth.user(req);
    if (!user) return send(res, 401, { detail: "Log in first." });
    if (req.url.startsWith("/api/admin/")) return await adminRoute(req, res, new URL(req.url, "http://x"), user);
    if (req.url === "/api/snapshot" && req.method === "GET") return send(res, 200, await buildSnapshot(pool));
    if (req.url === "/api/model" && req.method === "GET") return send(res, 200, await modelCard());
    // the recent runs and how each ended (server/runs.js): names, rounds and outcomes only, no hospital's metrics
    if (req.url === "/api/runs" && req.method === "GET") return send(res, 200, await listRuns(pool));
    const m = req.url.match(/^\/api\/round\/(start|pause|resume|stop)$/);
    if (m && req.method === "POST") {
      const body = await readJson(req);
      const rounds = Number.isInteger(body.rounds) && body.rounds > 0 ? body.rounds : undefined;
      const out = await relay(m[1], { rounds, force: body.force === true }, user);
      return send(res, out.status, out.body);
    }
    const url = new URL(req.url, "http://x");
    const a = url.pathname.match(/^\/api\/assess(\/pdf|\/ecg|\/ecg\/pdf)?$/);
    if (a && req.method === "POST") return await relayAssess(req, res, a[1] || "", url.searchParams.get("node"));
    return send(res, 404, { detail: "not found" });
  } catch (err) {
    console.warn("request failed:", err.message);
    return send(res, 503, { detail: err.message });
  }
});

// The snapshot stream is for the logged-in admin only: the upgrade is refused without a session.
const wss = new WebSocketServer({ noServer: true });
server.on("upgrade", async (req, socket, head) => {
  socket.on("error", () => {});
  try {
    if (new URL(req.url, "http://x").pathname !== "/ws" || !sameOrigin(req) || !(await auth.user(req))) {
      socket.end("HTTP/1.1 401 Unauthorized\r\nConnection: close\r\n\r\n");
      return;
    }
    wss.handleUpgrade(req, socket, head, (ws) => wss.emit("connection", ws, req));
  } catch (err) {
    console.warn("websocket upgrade failed:", err.message);
    socket.destroy();
  }
});
let latest = null;

async function tick() {
  if (wss.clients.size === 0) return;
  try {
    latest = JSON.stringify({ type: "snapshot", data: await buildSnapshot(pool) });
    for (const ws of wss.clients) if (ws.readyState === ws.OPEN) ws.send(latest);
  } catch (err) {
    console.warn("snapshot failed:", err.message);
  }
}

wss.on("connection", async (ws) => {
  try {
    ws.send(JSON.stringify({ type: "snapshot", data: await buildSnapshot(pool) }));
  } catch (err) {
    console.warn("initial snapshot failed:", err.message);
  }
});

// One "update" event per POST /update, as soon as the sending node logs it to updates_meta.
let lastUpdateId = null;
let polling = false;
async function tickUpdates() {
  if (polling) return;
  polling = true;
  try {
    if (lastUpdateId === null || wss.clients.size === 0) {
      lastUpdateId = await latestUpdateId(pool); // never replay history, only new sends
      return;
    }
    const rows = await updatesSince(pool, lastUpdateId);
    if (!rows.length) return;
    lastUpdateId = rows[rows.length - 1].id;
    const msg = JSON.stringify({ type: "update", data: rows });
    for (const ws of wss.clients) if (ws.readyState === ws.OPEN) ws.send(msg);
  } catch (err) {
    console.warn("update events failed:", err.message);
  } finally {
    polling = false;
  }
}

setInterval(tick, TICK_MS);
setInterval(tickUpdates, UPDATES_TICK_MS);
server.listen(PORT, () => console.log(`medchain dashboard (observer) on :${PORT}`));
