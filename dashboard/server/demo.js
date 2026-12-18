// The demo hub's network (server/demo-hub.js): a recording of a real run (server/demo-recording.json, written by
// scripts/record-demo.js) played on an endless loop, as the same snapshot and "update" messages a hub's /ws sends.
// After each pass the last frame (the finished run, at consensus) holds for `holdS` seconds, then it starts over.
// Time is passed in (milliseconds since the loop started), so node --test drives it without waiting.

import { completeModelCard, decodeRecording, frameIndexAt, updatesBetween } from "./replay.js";

export class DemoLoop {
  constructor(recording, { holdS = 12 } = {}) {
    // a recording made before the model card said whether the hospitals agreed gets that from its own frames
    this.frames = decodeRecording(recording).map((f) => ({ ...f, snapshot: completeModelCard(f.snapshot) }));
    this.updates = recording.updates || [];
    this.duration = this.frames[this.frames.length - 1].t;
    this.period = this.duration + holdS;
  }

  // Where the loop is at `ms`: which pass (from 1), and the time into the recording (held at its end).
  position(ms) {
    const s = Math.max(0, ms) / 1000;
    const pass = Math.floor(s / this.period);
    return { pass: pass + 1, t: Math.min(this.duration, Math.round((s - pass * this.period) * 1000) / 1000) };
  }

  // The snapshot showing at `ms`, as the hub's /ws sends it, plus `demo`: what the banner shows of the loop.
  snapshotAt(ms, now = new Date()) {
    const { pass, t } = this.position(ms);
    const { snapshot } = this.frames[frameIndexAt(this.frames, t)];
    return {
      ...snapshot,
      generated_at: now.toISOString(),
      demo: { pass, t: Math.round(t * 10) / 10, duration: this.duration, ended: t >= this.duration },
    };
  }

  // The update rows sent in (fromMs, toMs], across the loop's restarts (each pass's ids are its own).
  updatesBetween(fromMs, toMs) {
    if (toMs <= fromMs) return [];
    const a = this.position(fromMs);
    const b = this.position(toMs);
    const tag = (rows, pass) => rows.map((r) => ({ ...r, id: `${pass}-${r.id}` }));
    if (a.pass === b.pass) return tag(updatesBetween(this.updates, a.t, b.t), b.pass);
    // the loop restarted in between: the rest of the old pass, then the start of the new one
    return [...tag(updatesBetween(this.updates, a.t, this.duration), a.pass), ...tag(updatesBetween(this.updates, -1, b.t), b.pass)];
  }
}
