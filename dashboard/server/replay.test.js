// node --test: the demo hub's recording (server/replay.js): patches, what a public frame keeps, playback.

import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import {
  RECORDING_VERSION, decodeRecording, diff, encodeRecording, frameIndexAt, patch, publicSnapshot, updatesBetween,
} from "./replay.js";

const node = (id, round, extra = {}) => ({
  node_id: id, display_name: id.toUpperCase(), url: `https://${id}:8001`, status: "alive", current_round: round, ...extra,
});

const snap = (round, chain = ["a", "b", "c"]) => ({
  engine: "Q-GADMM (b=2)",
  nodes: chain.map((id) => node(id, round, { seconds_since_heartbeat: round % 5 })),
  topology: { chain, links: chain.slice(1).map((b, i) => `${chain[i]}|${b}`), left: [] },
  run: { run_id: "run-1", state: "running", total_rounds: 400, initiated_by: "admin", missing: [] },
  metrics: Object.fromEntries(chain.map((id) => [id, Array.from({ length: round }, (_, r) => ({ round: r + 1, loss: 1 / (r + 1) }))])),
  audit: [{ id: round, event: "update_received", sender: "a", receiver: "b", checksum: "ab", detail: { verified: true, ip: "10.0.0.1" } }],
  proofs: chain.map((id) => ({
    node_id: id, status: "verified", rejection: null, key_fingerprint: "ff",
    message: { host: { hostname: `${id}-laptop`, os: "macOS", tailscale_device: `${id}.ts.net` }, data_rows: 100, neighbours_rtt_ms: { b: 3 } },
  })),
});

test("a patch turns one value into the next, and appends to series that only grew", () => {
  const cases = [
    [null, { a: 1 }],
    [{ a: 1, b: [1, 2] }, { a: 1, b: [1, 2, 3] }],
    [{ a: 1, b: [1, 2] }, { a: 2, b: [9] }],
    [{ a: { x: 1, y: 2 } }, { a: { x: 1 } }],
    [[1, 2, 3], [1, 2]],
    [[3, 2, 1, 0], [6, 5, 4, 3]],
    [[{ id: 2 }, { id: 1 }], [{ id: 4 }, { id: 3 }, { id: 2 }, { id: 1 }]],
    [{ a: 1 }, 5],
    [snap(3), snap(4)],
    [snap(4), snap(4, ["a", "c", "d"])],
  ];
  for (const [prev, cur] of cases) assert.deepEqual(patch(prev, diff(prev, cur)), cur, JSON.stringify([prev, cur]));
  assert.equal(diff({ a: [1] }, { a: [1] }), undefined);
  assert.deepEqual(diff({ a: [1, 2] }, { a: [1, 2, 3] }), { $o: { a: { $a: [3] } } });
  assert.deepEqual(diff({ a: 1, gone: 2 }, { a: 1 }), { $o: {}, $d: ["gone"] });
  // a newest-first window (the audit journal): new rows in front, the oldest drop off the end
  assert.deepEqual(diff([3, 2, 1, 0], [5, 4, 3, 2]), { $p: [5, 4], n: 4 });
  assert.deepEqual(patch([3, 2, 1, 0], { $p: [5, 4], n: 4 }), [5, 4, 3, 2]);
  assert.deepEqual(patch([2, 1], diff([2, 1], [4, 3, 2, 1])), [4, 3, 2, 1]);
});

test("a public frame keeps the training but not where a hospital's computer is or what it runs", () => {
  const out = publicSnapshot({ ...snap(2), model: { available: true, unreachable: [{ node_id: "c", error: "connect ECONNREFUSED 10.0.0.3" }] } });
  assert.ok(out.nodes.every((n) => !("url" in n)));
  assert.deepEqual(out.nodes.map((n) => n.current_round), [2, 2, 2]);
  for (const p of out.proofs) {
    assert.equal(p.status, "verified");
    assert.deepEqual(p.message, { data_rows: 100, neighbours_rtt_ms: { b: 3 } });
  }
  assert.deepEqual(out.audit[0].detail, { verified: true });
  assert.equal(out.audit[0].checksum, "ab");
  assert.ok(!("initiated_by" in out.run) && out.run.run_id === "run-1");
  assert.deepEqual(out.model.unreachable, [{ node_id: "c" }]);
  assert.deepEqual(out.metrics, snap(2).metrics);
  const text = JSON.stringify(out);
  for (const leak of ["laptop", "macOS", "ts.net", "10.0.0", "https://", "admin"]) assert.ok(!text.includes(leak), leak);
});

test("a field the hub's snapshot gains later stays out of a public frame until it is allowed on purpose", () => {
  const s = snap(2);
  s.hub_address = "100.64.0.9:8100";
  s.nodes[0].tailscale_ip = "100.64.0.1";
  s.run.error = "connect ECONNREFUSED 10.0.0.3";
  s.audit[0].peer_ip = "10.0.0.2";
  s.proofs[0].message.clock_source = "ntp.internal.example";
  s.consensus = { edges: ["a|b"], series: [{ round: 1, "a|b": 0.5, note: "from 10.0.0.1" }], reached: false, node_url: "https://a" };
  s.model = { available: true, weights: [1], held_out: { auc: 0.8, host: "a-laptop" }, per_hospital: [{ node_id: "a", url: "https://a", held_out: { auc: 0.8 } }] };
  const text = JSON.stringify(publicSnapshot(s));
  for (const leak of ["100.64", "10.0.0", "https://", "ntp.internal", "a-laptop", "tailscale", "hub_address", "peer_ip", "error", "note"]) {
    assert.ok(!text.includes(leak), leak);
  }
  const out = publicSnapshot(s);
  assert.deepEqual(out.consensus.series, [{ round: 1, "a|b": 0.5 }]);
  assert.equal(out.model.held_out.auc, 0.8);
});

test("a recording plays back every frame exactly as recorded, made public", () => {
  const snapshots = [3, 4, 4, 5, 6].map((r, i) => ({ t: 100 + i * 1.04, snapshot: snap(r) }));
  const events = [
    { t: 99, rows: [{ sender: "a", receiver: "b", payload_bytes: 12, round: 2, status: "delivered" }] },
    { t: 101.2, rows: [{ sender: "a", receiver: "b", payload_bytes: 12, round: 4, status: "delivered" },
      { sender: "b", receiver: "c", payload_bytes: 12, round: 4, status: "failed" }] },
  ];
  const rec = encodeRecording(snapshots, events, { recordedAt: "2026-12-17T00:00:00Z" });
  assert.equal(rec.version, RECORDING_VERSION);
  assert.equal(rec.engine, "Q-GADMM (b=2)");
  assert.equal(rec.frames.length, 4, "an unchanged frame is not stored");
  assert.deepEqual(rec.frames.map((f) => f.t), [0, 1, 3.1, 4.2]);
  assert.equal(rec.duration_s, 4.2);
  assert.deepEqual(rec.updates, [[1.2, "a", "b", 12, 4]], "only delivered sends, from the first frame on");
  const frames = decodeRecording(JSON.parse(JSON.stringify(rec)));
  assert.deepEqual(frames.map((f) => f.snapshot), [3, 4, 5, 6].map((r) => publicSnapshot(snap(r))));
  // the series that only grow are stored once, not again in every frame
  assert.ok(JSON.stringify(rec.frames[3].patch).length < JSON.stringify(rec.frames[0].patch).length / 2);
  assert.throws(() => encodeRecording([]), /no snapshot frames/);
  assert.throws(() => decodeRecording({ version: 99, frames: [] }), /not a MedChain demo recording/);
});

test("playback shows the last frame at or before the time, and the sends since the previous tick", () => {
  const frames = [{ t: 0 }, { t: 1 }, { t: 3.1 }, { t: 4.2 }];
  assert.deepEqual([-1, 0, 0.5, 1, 3, 3.1, 4.2, 99].map((t) => frameIndexAt(frames, t)), [0, 0, 0, 1, 1, 2, 3, 3]);
  const updates = [[0, "a", "b", 12, 1], [1.2, "b", "a", 12, 1], [2, "b", "c", 12, 2]];
  assert.deepEqual(updatesBetween(updates, -Infinity, 0).map((u) => u.id), ["demo-0"]);
  assert.deepEqual(updatesBetween(updates, 0, 2), [
    { id: "demo-1", sender: "b", receiver: "a", payload_bytes: 12, round: 1, status: "delivered" },
    { id: "demo-2", sender: "b", receiver: "c", payload_bytes: 12, round: 2, status: "delivered" },
  ]);
  assert.deepEqual(updatesBetween(updates, 2, 3), []);
});

test("the shipped recording is a real run: a fourth hospital joins, and the chain reaches consensus", () => {
  const rec = JSON.parse(fs.readFileSync(new URL("./demo-recording.json", import.meta.url), "utf8"));
  const frames = decodeRecording(rec);
  const first = frames[0].snapshot;
  const last = frames[frames.length - 1].snapshot;
  assert.equal(first.topology.chain.length, 3);
  assert.equal(last.topology.chain.length, 4);
  assert.equal(last.run.state, "completed");
  assert.ok(last.consensus.reached && last.consensus.converged_round > 0);
  assert.ok(rec.updates.length > 0);
  assert.ok(last.model?.available, "the finished run's consensus model card");
  for (const { snapshot } of frames) {
    // the hub sees only the final model: no frame shows a hospital's weights mid-run, nor any per-hospital vector
    if (snapshot.model) {
      assert.ok(snapshot.model.final === true || snapshot.model.weights == null, `weights on a non-final card at ${snapshot.model.round}`);
      assert.ok((snapshot.model.per_hospital || []).every((h) => !Object.values(h).some(Array.isArray)));
    }
    assert.ok(snapshot.nodes.every((n) => !("url" in n)));
    assert.ok(snapshot.proofs.every((p) => !p.message?.host));
    assert.deepEqual(snapshot, publicSnapshot(snapshot), "every frame is exactly its own public form");
  }
  // and nothing in the whole file looks like an address, a host, a credential or who ran it
  const text = JSON.stringify(rec);
  for (const pattern of [/https?:\/\//, /\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b/, /ts\.net/, /localhost/, /\.local\b/, /initiated_by/,
    /token|secret|password/i, /"host"/, /hostname/, /@/]) {
    assert.ok(!pattern.test(text), String(pattern));
  }
});

test("a model card's weights go public only when it is final: never a hospital's model mid-run", () => {
  const card = (extra) => ({ generated_at: "x", model: { available: true, run_id: "r", run_state: "running", round: 17,
    features: ["age", "intercept"], weights: [0.77, -1], final: false, all_done: false,
    per_hospital: [{ node_id: "a", round: 17, weights: [0.77, -1], held_out: { auc: 0.8, theta: [1, 2] } }], ...extra } });
  const mid = publicSnapshot(card({})).model;
  assert.equal(mid.weights, null, "a running card loses its weights");
  assert.ok(!("weights" in mid.per_hospital[0]) && !("theta" in mid.per_hospital[0].held_out));
  assert.equal(publicSnapshot(card({ final: "yes" })).model.weights, null, "only final === true counts");
  assert.equal(publicSnapshot(card({ run_state: "completed", all_done: true })).model.weights, null, "completed is not final");
  const fin = publicSnapshot(card({ run_state: "completed", all_done: true, final: true })).model;
  assert.deepEqual(fin.weights, [0.77, -1], "the agreed model, after every hospital finished at consensus");
  assert.deepEqual(publicSnapshot(publicSnapshot(card({}))), publicSnapshot(card({})), "its own public form");
});
