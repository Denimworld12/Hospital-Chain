// What the organiser console's header says about the run, on every page (the run chip): no run, the round a
// running run is on, or how the last one ended. Pure functions only: no React, no window, so node --test covers it.

import { runStateLabel } from "./overview.js";

// The round a run is on: the furthest round any online hospital reports.
function currentRound(snapshot) {
  return Math.max(0, ...(snapshot?.nodes || []).filter((n) => n.status === "alive").map((n) => n.current_round || 0));
}

// { tone, label } for the header's run chip. tone is one of the Status tones (src/ui): active (running),
// waiting (paused, or no live data yet), ok (agreed), attention (ended without agreement or failed), idle.
export function runChip(snapshot, connection = "live") {
  if (!snapshot) return { tone: "waiting", label: connection === "live" ? "Loading" : "Connecting to your hub" };
  const run = snapshot.run;
  if (!run) return { tone: "idle", label: "No run" };
  const id = run.run_id;
  const of = run.total_rounds ? ` of ${run.total_rounds}` : "";
  switch (run.state) {
    case "running":
      return { tone: "active", label: `${id} · round ${currentRound(snapshot)}${of}` };
    case "paused":
      return { tone: "waiting", label: `${id} · paused at round ${currentRound(snapshot)}` };
    case "completed":
      return { tone: "ok", label: `${id} · completed` };
    case "ended_without_consensus":
    case "failed":
      return { tone: "attention", label: `${id} · ${runStateLabel(run.state)}` };
    default:
      return { tone: "idle", label: `${id} · ${runStateLabel(run.state)}` };
  }
}

// Whether the console's data is live; when not, the header says so next to the chip ("Reconnecting").
export function connectionNote(connection) {
  if (connection === "live") return null;
  const words = { connecting: "Connecting", reconnecting: "Reconnecting", unsupported: "Not live" };
  return words[connection] || "Not live";
}
