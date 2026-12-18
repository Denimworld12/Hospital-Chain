// The Settings tab's words for its facts. Pure functions only: no React, no window, so node --test covers them.

import { checkIns } from "./memberStatus.js";

// "7 seconds", "4 hours", "1 day 6 hours": a setting's length, in words.
export function durationText(seconds) {
  const s = Math.max(0, Math.round(Number(seconds) || 0));
  const unit = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  if (s < 60) return unit(s, "second");
  if (s < 3600) return s % 60 ? `${unit(Math.floor(s / 60), "minute")} ${unit(s % 60, "second")}` : unit(s / 60, "minute");
  if (s < 86400) {
    const m = Math.round((s % 3600) / 60);
    return m ? `${unit(Math.floor(s / 3600), "hour")} ${unit(m, "minute")}` : unit(s / 3600, "hour");
  }
  const h = Math.round((s % 86400) / 3600);
  return h ? `${unit(Math.floor(s / 86400), "day")} ${unit(h, "hour")}` : unit(s / 86400, "day");
}

// The versions the hospitals run, from their signed check-ins (node/proof.py sends image_version): [{ version,
// names }], the most common first. A hospital that has never checked in is left out: its version is unknown.
export function hospitalVersions(snapshot) {
  const by = new Map();
  for (const p of checkIns(snapshot)) {
    const v = p.message?.image_version;
    if (!v) continue;
    by.set(v, [...(by.get(v) || []), p.display_name]);
  }
  return [...by].map(([version, names]) => ({ version, names }))
    .sort((a, b) => b.names.length - a.names.length || a.version.localeCompare(b.version));
}
