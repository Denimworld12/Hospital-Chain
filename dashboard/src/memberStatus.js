// A hospital's status in words a person understands, the same everywhere the console shows it. The hub calls a
// member down once its heartbeat is older than 7 s (server/snapshot.js STALE_AFTER_S, the threshold Start's guard
// uses); the words soften the first minute so a laptop that blinks does not read as gone:
//   - heartbeat within 7 s: "Online"
//   - silent for 7 to 60 s: "Reconnecting" (23 s)
//   - silent for over 60 s: "Offline since 09:12" (3 h ago)
//   - listed in the chain but never heard from: "Joined, not connected yet"
// Pure functions only: no React, no window, so node --test covers them.

// After this long without a heartbeat a member reads as offline rather than reconnecting.
export const RECONNECTING_FOR_S = 60;

// "12 s", "4 min", "3 h", "2 days": how long ago, for a sentence.
export function agoText(seconds) {
  const s = Math.max(0, seconds);
  if (s >= 2 * 86400) return `${Math.round(s / 86400)} days`;
  if (s >= 5400) return `${Math.round(s / 3600)} h`;
  if (s >= 90) return `${Math.round(s / 60)} min`;
  return `${Math.round(s)} s`;
}

// "09:12": a moment as the organiser's own clock shows it, 24-hour. Hours and minutes only: the "3 h ago" beside
// it carries the day when it is not today.
export function clockTime(ms) {
  const d = new Date(ms);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

// The moment a snapshot was taken (the hub's clock), else now: what "N seconds ago" counts back from.
export function snapshotTime(snapshot) {
  const t = Date.parse(snapshot?.generated_at ?? "");
  return Number.isFinite(t) ? t : Date.now();
}

// One member's status: { state, tone, label, detail, sentence }.
// state is "online" | "reconnecting" | "offline" | "not-connected"; tone is a Status tone (src/ui);
// label and detail are the words for a Status ("Offline since 09:12", "3 h ago"); sentence reads after the
// hospital's name ("St Mary's has been offline since 09:12 (3 h ago)").
// `now` is the snapshot's time in ms (snapshotTime).
export function memberStatus(node, now = Date.now()) {
  const s = node?.seconds_since_heartbeat;
  if (node?.status === "alive") {
    return { state: "online", tone: "ok", label: "Online", detail: null, sentence: "is online" };
  }
  if (s == null) {
    return { state: "not-connected", tone: "idle", label: "Joined, not connected yet", detail: null,
      sentence: "has joined but has not connected yet" };
  }
  if (s <= RECONNECTING_FOR_S) {
    return { state: "reconnecting", tone: "waiting", label: "Reconnecting", detail: agoText(s),
      sentence: `is reconnecting (connection lost ${agoText(s)} ago)` };
  }
  const since = clockTime(now - s * 1000);
  return { state: "offline", tone: "attention", label: `Offline since ${since}`, detail: `${agoText(s)} ago`,
    sentence: `has been offline since ${since} (${agoText(s)} ago)` };
}

// A status as one phrase: "Offline since 09:12 (3 h ago)", "Reconnecting (23 s)", "Online".
export function statusText(st) {
  return st.detail ? `${st.label} (${st.detail})` : st.label;
}

// A status short enough for a label on the topology map: "Online", "Reconnecting 8 s", "Offline since 09:12",
// "Not connected yet". Never a made-up time for a member that has never reported.
export function shortStatus(st) {
  if (st.state === "reconnecting") return `Reconnecting ${st.detail}`;
  if (st.state === "not-connected") return "Not connected yet";
  return st.label;
}

// A hospital's signed check-ins (node/proof.py, every 10 s, checked by the hub): the words for its newest one.
// A quiet hospital reads "None since 09:12" rather than a vague "no recent message".
export function checkInStatus(proof, now = Date.now()) {
  switch (proof?.status) {
    case "verified":
      return { tone: "ok", label: "Signature verified" };
    case "rejected":
      return { tone: "attention", label: "Refused" };
    case "stale":
      return proof.seconds_since_proof == null ? { tone: "idle", label: "None recently" }
        : { tone: "idle", label: `None since ${clockTime(now - proof.seconds_since_proof * 1000)}` };
    default:
      return { tone: "idle", label: "None yet" };
  }
}

// Every hospital's signed check-ins, for a list: the training order's members (a member that never sent one reads
// "None yet"), then any hospital outside it that is still checking in (a removed one goes quiet and drops off).
// Each row is a snapshot proof ({ node_id, display_name, status, seconds_since_proof, key_fingerprint, rejection,
// message }) with display_name taken from the member list when the hub knows it.
export function checkIns(snapshot) {
  const chain = snapshot?.topology?.chain || [];
  const names = Object.fromEntries((snapshot?.nodes || []).map((n) => [n.node_id, n.display_name]));
  const byId = Object.fromEntries((snapshot?.proofs || []).map((p) => [p.node_id, p]));
  const outside = Object.keys(byId).filter((id) => !chain.includes(id) && byId[id].status === "verified");
  return [...new Set([...chain, ...outside])].map((id) => {
    const p = byId[id] || { node_id: id, status: "none", message: null, seconds_since_proof: null };
    return { ...p, display_name: names[id] || p.display_name || id };
  });
}

// The details under a hospital's check-in, as the old Signed check-ins page showed them: the key that signs its
// messages (what an organiser checks against the fingerprint the hospital reads out), how long ago its last signed
// message arrived, how many data rows it reports (a count, never the rows), and whether it is in the training order.
// [{ key, text }], only the ones the snapshot knows.
export function checkInFacts(proof, chain = []) {
  const facts = [];
  if (proof?.key_fingerprint) facts.push({ key: "fingerprint", text: `Key ${proof.key_fingerprint}` });
  if (proof?.seconds_since_proof != null) {
    facts.push({ key: "last", text: `Last signed message ${agoText(proof.seconds_since_proof)} ago` });
  }
  const rows = proof?.message?.data_rows;
  if (rows != null) facts.push({ key: "rows", text: `${rows} data ${rows === 1 ? "row" : "rows"}` });
  facts.push({ key: "order", text: chain.includes(proof?.node_id) ? "In the training order" : "Not in the training order" });
  return facts;
}
