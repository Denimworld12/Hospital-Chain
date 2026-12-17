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

// What a public page may show of a snapshot. The demo is for anyone, so it keeps the training (chain, metrics,
// consensus, communication, the audit journal's update rows, the signature status) and drops what says where a
// hospital's computer is or what it runs: node URLs, the signed proofs' host facts, audit details beyond the
// checksum check, and the run's initiator.
export function publicSnapshot(s) {
  if (!isObject(s)) return s;
  const out = { ...s };
  out.nodes = (s.nodes || []).map((n) => {
    const copy = { ...n };
    delete copy.url;
    return copy;
  });
  out.proofs = (s.proofs || []).map((p) => {
    const m = p.message || {};
    return {
      ...p,
      rejection: null,
      message: p.message ? { data_rows: m.data_rows ?? null, neighbours_rtt_ms: m.neighbours_rtt_ms ?? null } : null,
    };
  });
  out.audit = (s.audit || []).map((r) => ({
    ...r,
    detail: r.detail && typeof r.detail.verified === "boolean" ? { verified: r.detail.verified } : null,
  }));
  if (s.run) {
    out.run = { ...s.run };
    delete out.run.initiated_by;
  }
  // the consensus model card (GET /api/model) the record script adds: who did not answer, but not why
  if (isObject(s.model)) out.model = { ...s.model, unreachable: (s.model.unreachable || []).map((u) => ({ node_id: u.node_id })) };
  return out;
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
