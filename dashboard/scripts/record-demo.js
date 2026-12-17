#!/usr/bin/env node
// Records the demo hub's network (server/demo-hub.js) from a real, running stack: it logs in to the dashboard as the admin,
// presses Start, has a hospital join mid-run, and keeps the snapshot frames and update events the dashboard's
// /ws pushes until the run is over. The frames go through server/replay.js's publicSnapshot (no node URLs, no host
// facts) and are stored as patches in server/demo-recording.json, which a demo hub plays on a loop.
//
//   docker compose up -d --build --wait                          # A - B - C, with MEDCHAIN_ADMIN_PASSWORD set
//   MEDCHAIN_ADMIN_PASSWORD=... node scripts/record-demo.js      # from dashboard/
//
// Options (all optional):
//   --dashboard URL       the dashboard to record (default http://localhost:8080)
//   --out FILE            where to write the recording (default server/demo-recording.json)
//   --join-cmd "CMD"      the shell command that starts the joining hospital
//                         (default: docker compose --profile join up -d hospital-d, run from the repository root)
//   --join-after N        start the joiner once the run reaches round N (default 5; 0: no join)
//   --rounds N            the run's round limit (default: each node's configured training.rounds)
//   --tail S              seconds to keep recording after the run ends (default 8)
//   --max S               give up after this many seconds (default 900)

import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import WebSocket from "ws";
import { encodeRecording } from "../server/replay.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "../..");

export function parseArgs(argv) {
  const opts = {
    dashboard: "http://localhost:8080",
    out: path.resolve(HERE, "../server/demo-recording.json"),
    joinCmd: "docker compose --profile join up -d hospital-d",
    joinAfter: 5,
    rounds: null,
    tail: 8,
    max: 900,
  };
  const names = { "--dashboard": "dashboard", "--out": "out", "--join-cmd": "joinCmd", "--join-after": "joinAfter",
    "--rounds": "rounds", "--tail": "tail", "--max": "max" };
  for (let i = 0; i < argv.length; i++) {
    const key = names[argv[i]];
    if (!key || i + 1 >= argv.length) throw new Error(`unknown or incomplete option: ${argv[i]}`);
    const value = argv[++i];
    opts[key] = ["joinAfter", "rounds", "tail", "max"].includes(key) ? Number(value) : value;
  }
  if (opts.out) opts.out = path.resolve(opts.out);
  return opts;
}

// The highest round any alive hospital has reached in a snapshot.
export const roundOf = (s) => Math.max(0, ...(s?.nodes || []).filter((n) => n.status === "alive").map((n) => n.current_round || 0));

// The run is over: it ran, and no alive hospital is still running or paused.
export const runOver = (s, runId) => !!s?.run && s.run.run_id === runId && !["running", "paused", "stalled"].includes(s.run.state);

async function login(base, password) {
  const res = await fetch(`${base}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Origin: base },
    body: JSON.stringify({ username: "admin", password }),
  });
  if (!res.ok) throw new Error(`login refused (${res.status}): ${await res.text()}`);
  const cookie = (res.headers.get("set-cookie") || "").split(";")[0];
  if (!cookie) throw new Error("login answered without a session cookie");
  return cookie;
}

async function api(base, cookie, route, body) {
  const res = await fetch(`${base}${route}`, {
    method: body === undefined ? "GET" : "POST",
    headers: { Cookie: cookie, Origin: base, ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(`${route} answered ${res.status}: ${data.detail || JSON.stringify(data)}`);
  return data;
}

function runShell(cmd) {
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, { cwd: REPO, shell: true, stdio: "inherit" });
    child.on("exit", (code) => (code === 0 ? resolve() : reject(new Error(`"${cmd}" exited ${code}`))));
  });
}

async function record(opts) {
  const password = process.env.MEDCHAIN_ADMIN_PASSWORD;
  if (!password) throw new Error("set MEDCHAIN_ADMIN_PASSWORD (the stack's dashboard admin password)");
  const base = opts.dashboard.replace(/\/+$/, "");
  const cookie = await login(base, password);

  const snapshots = [];
  const updates = [];
  let model = null;
  const now = () => performance.now() / 1000;
  const ws = new WebSocket(`${base.replace(/^http/, "ws")}/ws`, { headers: { Cookie: cookie, Origin: base } });
  await new Promise((resolve, reject) => {
    ws.once("open", resolve);
    ws.once("error", reject);
  });
  ws.on("message", (raw) => {
    const msg = JSON.parse(String(raw));
    if (msg.type === "snapshot") snapshots.push({ t: now(), snapshot: { ...msg.data, model } });
    else if (msg.type === "update") updates.push({ t: now(), rows: msg.data });
  });

  const started = await api(base, cookie, "/api/round/start", opts.rounds ? { rounds: opts.rounds } : {});
  const runId = started.run_id;
  console.log(`recording run ${runId} (${started.engine})`);
  const t0 = now();
  let joined = !opts.joinAfter;
  let overAt = null;
  let lastModel = 0;
  while (now() - t0 < opts.max) {
    await new Promise((r) => setTimeout(r, 500));
    const latest = snapshots[snapshots.length - 1]?.snapshot;
    if (now() - lastModel >= 5) {
      lastModel = now();
      model = await api(base, cookie, "/api/model").catch(() => model);
    }
    if (!joined && roundOf(latest) >= opts.joinAfter) {
      joined = true;
      console.log(`round ${roundOf(latest)}: ${opts.joinCmd}`);
      await runShell(opts.joinCmd);
    }
    if (overAt === null && runOver(latest, runId)) {
      overAt = now();
      console.log(`run ${latest.run.state} at round ${roundOf(latest)}`);
    }
    if (overAt !== null && now() - overAt >= opts.tail) break;
  }
  ws.close();
  if (overAt === null) throw new Error(`the run did not finish within ${opts.max}s`);
  // a last model card, from the finished run
  model = await api(base, cookie, "/api/model").catch(() => model);
  snapshots[snapshots.length - 1].snapshot.model = model;
  return encodeRecording(snapshots.filter((s) => s.t >= t0 - 2), updates);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const opts = parseArgs(process.argv.slice(2));
  record(opts)
    .then((rec) => {
      fs.mkdirSync(path.dirname(opts.out), { recursive: true });
      fs.writeFileSync(opts.out, `${JSON.stringify(rec)}\n`);
      const kb = Math.round(fs.statSync(opts.out).size / 1024);
      console.log(`wrote ${opts.out}: ${rec.frames.length} frames, ${rec.updates.length} updates, ${rec.duration_s}s, ${kb} KiB`);
    })
    .catch((err) => {
      console.error(`record-demo: ${err.message}`);
      process.exit(1);
    });
}
