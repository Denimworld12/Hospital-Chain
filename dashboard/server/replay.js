// The demo hub's recording (server/demo-hub.js): snapshot frames the record script (scripts/record-demo.js) took
// from a real stack's /ws, stored as patches so the series that only grow (metrics, consensus, communication) are
// not repeated in every frame. Pure functions only (no I/O), shared by the record script and the demo hub.
//
// A recording: { version, recorded_at, engine, duration_s, frames: [{ t, patch }], updates: [[t, sender,
// receiver, payload_bytes, round]] }. t is seconds since the first frame. The first frame's patch is the whole
// snapshot; each later one is the change from the frame before it.

export const RECORDING_VERSION = 1;

const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// The change from `prev` to `cur`: undefined when nothing changed, otherwise one of
//   { $r: value }                      replace (any value)
//   { $a: [items] }                    append to an array whose old items are unchanged
//   { $p: [items], n }                 put items in front of an array and keep its first n (a newest-first
//                                      window, such as the audit journal's latest rows)
//   { $o: { key: patch }, $d: [keys] } patch an object's keys; $d lists the keys removed
export function diff(prev, cur) {
  if (same(prev, cur)) return undefined;
  if (Array.isArray(prev) && Array.isArray(cur) && cur.length > prev.length && prev.every((v, i) => same(v, cur[i]))) {
    return { $a: cur.slice(prev.length) };
  }
  if (Array.isArray(prev) && Array.isArray(cur)) {
    const k = shiftedBy(prev, cur);
    if (k !== null) return { $p: cur.slice(0, k), n: cur.length };
  }
  if (isObject(prev) && isObject(cur)) {
    const $o = {};
    for (const key of Object.keys(cur)) {
      const d = key in prev ? diff(prev[key], cur[key]) : { $r: cur[key] };
      if (d !== undefined) $o[key] = d;
    }
    const $d = Object.keys(prev).filter((key) => !(key in cur));
    return $d.length ? { $o, $d } : { $o };
  }
  return { $r: cur };
}

// The fewest new items k (at least one old item kept) such that cur is k new items followed by prev's first items.
function shiftedBy(prev, cur) {
  const a = prev.map((v) => JSON.stringify(v));
  const b = cur.map((v) => JSON.stringify(v));
  for (let k = 1; k < b.length; k++) {
    const rest = b.length - k;
    if (rest <= a.length && b.slice(k).every((v, i) => v === a[i])) return k;
  }
  return null;
}

// `prev` with `patch` applied (a new value: `prev` is not changed).
export function patch(prev, p) {
  if (p === undefined) return prev;
  if ("$r" in p) return p.$r;
  if ("$a" in p) return [...(Array.isArray(prev) ? prev : []), ...p.$a];
  if ("$p" in p) return [...p.$p, ...(Array.isArray(prev) ? prev : [])].slice(0, p.n);
  const out = { ...(isObject(prev) ? prev : {}) };
  for (const [key, sub] of Object.entries(p.$o || {})) out[key] = patch(out[key], sub);
  for (const key of p.$d || []) delete out[key];
  return out;
}

// What a public page may show of a snapshot: an allowlist of the fields the demo's pages render, so a field added
// to the hub's snapshot later stays out of the next recording until it is added here on purpose. It keeps the
// training (chain, metrics, consensus, communication, the audit journal's update rows, the signature status) and
// leaves out what says where a hospital's computer is or what it runs (node URLs, the signed proofs' host facts),
// audit details beyond the checksum check, error text, and who started the run.
const pick = (o, keys) => (isObject(o) ? Object.fromEntries(keys.filter((k) => k in o).map((k) => [k, o[k]])) : null);
const list = (a, fn) => (Array.isArray(a) ? a.map(fn) : []);
// a row of a series: its numbers only (series rows are keyed by round, node or edge id)
const numbers = (o) => (isObject(o) ? Object.fromEntries(Object.entries(o).filter(([, v]) => v === null || typeof v === "number")) : null);
const ids = (a) => list(a, String);

const NODE = ["node_id", "display_name", "patients", "neighbours", "engine", "run_id", "run_state", "current_round", "epoch",
  "chain", "in_chain", "membership_round", "registered_at", "seconds_since_heartbeat", "status"];
const AUDIT = ["id", "ts", "node_id", "event", "run_id", "round", "sender", "receiver", "payload_bytes", "checksum"];
const CONSENSUS = ["edges", "epsilon", "latest_round", "latest_max", "reached", "converged_round", "epoch", "epoch_start_round"];
const COMM = ["round", "bytes_this_round", "full_precision_bytes_this_round", "ref32_bytes_this_round", "messages_this_round",
  "failed_this_round", "hospitals_this_round", "total_bytes", "ref32_total_bytes", "coordinate_bytes_total", "messages_total",
  "d", "bits", "hospitals", "links", "packets_per_round"];
// No "weights" here: a card's weights go public only when the card is final (the agreed model, read after every
// hospital finished at consensus), never a hospital's model mid-run, whatever hub the recording came from.
const MODEL = ["available", "run_id", "run_state", "engine", "round", "converged_round", "hospitals", "features",
  "max_residual", "all_done", "final", "older_versions"];

export function publicSnapshot(s) {
  if (!isObject(s)) return s;
  const out = pick(s, ["generated_at", "engine", "heartbeat_stale_after_s"]);
  out.nodes = list(s.nodes, (n) => ({ ...pick(n, NODE), neighbours: ids(n?.neighbours), chain: n?.chain == null ? null : ids(n.chain) }));
  out.topology = s.topology
    ? { ...pick(s.topology, ["epoch", "membership_round"]), chain: ids(s.topology.chain), links: ids(s.topology.links), left: ids(s.topology.left) }
    : null;
  out.run = s.run
    ? { ...pick(s.run, ["run_id", "total_rounds", "engine", "started_at", "state"]),
      missing: list(s.run.missing, (m) => pick(m, ["node_id", "display_name"])) }
    : null;
  out.metrics = isObject(s.metrics)
    ? Object.fromEntries(Object.entries(s.metrics).map(([id, rows]) => [id, list(rows, (r) => pick(r, ["round", "loss", "accuracy", "train_loss"]))]))
    : {};
  out.network_loss = list(s.network_loss, numbers);
  out.consensus = s.consensus ? { ...pick(s.consensus, CONSENSUS), edges: ids(s.consensus.edges), series: list(s.consensus.series, numbers) } : null;
  out.comm = s.comm ? { ...pick(s.comm, COMM), per_round: list(s.comm.per_round, numbers) } : null;
  out.audit = list(s.audit, (r) => ({
    ...pick(r, AUDIT),
    detail: r?.detail && typeof r.detail.verified === "boolean" ? { verified: r.detail.verified } : null,
  }));
  out.proofs = list(s.proofs, (p) => ({
    ...pick(p, ["node_id", "display_name", "enrolled", "status", "seconds_since_proof", "key_fingerprint"]),
    rejection: null,
    message: p?.message ? { data_rows: p.message.data_rows ?? null, neighbours_rtt_ms: numbers(p.message.neighbours_rtt_ms) } : null,
  }));
  // the consensus model card (GET /api/model) the record script adds: who did not answer, but not why
  if (isObject(s.model)) {
    out.model = {
      ...pick(s.model, MODEL),
      weights: s.model.final === true && Array.isArray(s.model.weights) ? s.model.weights.filter((w) => typeof w === "number") : null,
      held_out: numbers(s.model.held_out),
      per_hospital: list(s.model.per_hospital, (h) => ({ ...pick(h, ["node_id", "display_name", "round", "run_state", "max_residual"]), held_out: numbers(h?.held_out) })),
      ...(isObject(s.model.final_from)
        ? { final_from: { ...pick(s.model.final_from, ["node_id", "display_name"]), held_out: numbers(s.model.final_from.held_out) } } : {}),
      unreachable: list(s.model.unreachable, (u) => ({ node_id: u?.node_id })),
    };
  }
  return out;
}

// A snapshot whose model card was recorded before the card said whether every hospital had finished (no `all_done`,
// no `max_residual`: recordings made before the hub stopped reading weights mid-run), with those two filled in from
// what the same snapshot recorded: the largest gap between neighbours at the card's round (the consensus series),
// and all_done when the run completed at consensus and every hospital in the chain stopped on the card's round,
// completed. Weights are never filled in (`final` stays unset): the demo shows no model. A current card, or a
// snapshot with no card, comes back as it is.
export function completeModelCard(s) {
  const m = s?.model;
  if (!isObject(m) || !m.available || "all_done" in m) return s;
  const row = list(s.consensus?.series, (r) => r).find((r) => r?.round === m.round);
  const gaps = row ? Object.entries(row).filter(([k, v]) => k !== "round" && typeof v === "number").map(([, v]) => v) : [];
  const chain = s.topology?.chain || [];
  const members = list(s.nodes, (n) => n).filter((n) => chain.includes(n?.node_id));
  const allDone = m.run_state === "completed" && m.converged_round != null && chain.length > 0
    && members.length === chain.length
    && members.every((n) => n.run_state === "completed" && n.current_round === m.round);
  return { ...s, model: { ...m, max_residual: m.max_residual ?? (gaps.length ? Math.max(...gaps) : null), all_done: allDone } };
}

// A recording from timed snapshots ([{ t, snapshot }], t in seconds, ascending) and timed update events
// ([{ t, rows }], rows as the /ws "update" message carries them). Every snapshot goes through publicSnapshot.
export function encodeRecording(snapshots, updateEvents = [], { recordedAt = new Date().toISOString() } = {}) {
  if (!snapshots.length) throw new Error("no snapshot frames to record");
  const t0 = snapshots[0].t;
  const frames = [];
  let prev;
  for (const { t, snapshot } of snapshots) {
    const cur = publicSnapshot(snapshot);
    const p = frames.length === 0 ? { $r: cur } : diff(prev, cur);
    if (p !== undefined) frames.push({ t: round1(t - t0), patch: p });
    prev = cur;
  }
  const updates = [];
  for (const { t, rows } of updateEvents) {
    if (t < t0) continue;
    for (const r of rows) {
      if (r.status !== "delivered") continue;
      updates.push([round1(t - t0), r.sender, r.receiver, r.payload_bytes ?? null, r.round ?? null]);
    }
  }
  return {
    version: RECORDING_VERSION,
    recorded_at: recordedAt,
    engine: prev?.engine ?? null,
    duration_s: frames[frames.length - 1].t,
    frames,
    updates,
  };
}

const round1 = (v) => Math.round(v * 10) / 10;

// Every frame's whole snapshot, in order: [{ t, snapshot }].
export function decodeRecording(rec) {
  if (!rec || rec.version !== RECORDING_VERSION || !Array.isArray(rec.frames) || !rec.frames.length) {
    throw new Error("not a MedChain demo recording");
  }
  let cur;
  return rec.frames.map(({ t, patch: p }) => {
    cur = patch(cur, p);
    return { t, snapshot: cur };
  });
}

// The index of the frame showing at time t (the last one at or before t; the first before it starts).
export function frameIndexAt(frames, t) {
  let lo = 0;
  let hi = frames.length - 1;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (frames[mid].t <= t) lo = mid;
    else hi = mid - 1;
  }
  return lo;
}

// The update events between two playback times, (from, to], as the /ws "update" rows the topology animates.
// Their ids only need to be unique among the envelopes in flight.
export function updatesBetween(updates, from, to) {
  const rows = [];
  for (let i = 0; i < updates.length; i++) {
    const [t, sender, receiver, payload_bytes, round] = updates[i];
    if (t > from && t <= to) rows.push({ id: `demo-${i}`, sender, receiver, payload_bytes, round, status: "delivered" });
  }
  return rows;
}
