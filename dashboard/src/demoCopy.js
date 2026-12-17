// The read-only demo's words for a stranger (/demo, server/demo-hub.js): the engine's terms (head and tail groups,
// membership epoch, primal residual, epsilon, b=2) said plainly. Pure functions only, so node --test checks them.
// The organiser console keeps its own words; these apply where the page is read-only (capabilities.js).

import { engineInfo } from "./components/ui.jsx";

// "2-bit Q-GADMM, the default" for "Q-GADMM (b=2)" (config/*.yaml: engine qgadmm, bits 2).
export function plainEngine(label) {
  const { family, bits } = engineInfo(label || "");
  if (family === "qgadmm") return `${bits}-bit Q-GADMM${bits === 2 ? ", the default" : ""}`;
  if (family === "gadmm_fp") return "full-precision GADMM";
  return "the simple gossip baseline";
}

const RUN_WORDS = { running: "training", paused: "paused", stalled: "waiting for a hospital", completed: "finished",
  ended_without_consensus: "ended without agreement", stopped: "stopped" };

// The demo's run bar: "Run 1 · training", "Run 1 · finished" (the demo plays one run; its id means nothing to a
// stranger).
export function demoRunLabel(run) {
  if (!run) return "No training run yet";
  return `Run 1 · ${RUN_WORDS[run.state] || run.state || "starting"}`;
}

// The hospital whose joining changed the chain: the chain member that registered last, when one did after all the
// others and nobody left. Null when that cannot be told (then the page says only that the chain changed).
export function joinedHospital(snapshot) {
  const chain = snapshot?.topology?.chain || [];
  if (chain.length < 2 || (snapshot?.topology?.left || []).length) return null;
  const members = (snapshot?.nodes || []).filter((n) => chain.includes(n.node_id) && n.registered_at);
  if (members.length !== chain.length) return null;
  const sorted = [...members].sort((a, b) => String(a.registered_at).localeCompare(String(b.registered_at)));
  const [prev, last] = sorted.slice(-2);
  return prev.registered_at === last.registered_at ? null : last;
}
