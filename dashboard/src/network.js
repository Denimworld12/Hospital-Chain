// What the Network tab (/app/network, pages/Network.jsx) makes of a snapshot and the hub's invite list: the member
// table, the three tiles, the training-order diagram, the open invites, the attention banner and what removing a
// member does. Pure functions only: no React, no window, so node --test covers them. Status words come from
// memberStatus.js, Start's reasons and the attention list from overview.js, so every tab says the same thing.

import { agoText, clockTime, memberStatus, snapshotTime } from "./memberStatus.js";
import { attention, chainHospitals, onlineHospitals, runActive } from "./overview.js";

const name = (n) => n?.display_name || n?.node_id;
// What the directory has on record for a hospital (snapshot.hospitals, server/snapshot.js hospitalsFrom), or null.
const onRecord = (snapshot, nodeId) => (snapshot?.hospitals || []).find((h) => h.node_id === nodeId) || null;

// The member table: the chain's hospitals in training order, then the ones that left or were removed (still
// reported by their own row, so the organiser sees they are gone rather than missing). A removed kit hospital that
// never reached the observer has no row of its own; its directory record still gives it one, so Re-admit is offered.
// Each row: { node_id, name, status (memberStatus, or a "removed" or "left" status), heard (when an online member
// last reported), patients (null once out: its data no longer counts), position (1-based, null once out), of,
// inChain, removable, readmittable (a removed kit hospital the organiser can let back in), round }.
export function memberRows(snapshot) {
  const now = snapshotTime(snapshot);
  const chain = chainHospitals(snapshot);
  const running = runActive(snapshot);
  const rows = chain.map((n, i) => {
    const st = memberStatus(n, now);
    const s = n.seconds_since_heartbeat;
    return {
      node_id: n.node_id, name: name(n), status: st,
      heard: st.state === "online" && s != null ? `last heard ${agoText(s)} ago` : null,
      patients: n.patients ?? null, position: i + 1, of: chain.length, inChain: true, removable: true,
      readmittable: false, round: running && st.state === "online" ? n.current_round || 0 : null,
    };
  });
  const inChain = new Set(chain.map((n) => n.node_id));
  const left = new Set(snapshot?.topology?.left || []);
  for (const n of snapshot?.nodes || []) {
    if (inChain.has(n.node_id) || !(left.has(n.node_id) || n.in_chain === false)) continue;
    const record = onRecord(snapshot, n.node_id);
    const status = record?.removed
      ? { state: "removed", tone: "idle", label: "Removed", detail: record.removed_by ? `by ${record.removed_by}` : null,
        sentence: "was removed from the network" }
      : { state: "left", tone: "idle", label: "Left or removed", detail: null,
        sentence: "has left the network or was removed" };
    rows.push({
      node_id: n.node_id, name: record?.display_name || name(n), status,
      heard: null, patients: null, position: null, of: chain.length, inChain: false, removable: false,
      readmittable: !!record?.readmittable, round: null,
    });
  }
  const listed = new Set(rows.map((r) => r.node_id));
  for (const record of snapshot?.hospitals || []) {
    if (!record.removed || !record.readmittable || listed.has(record.node_id)) continue;
    rows.push({
      node_id: record.node_id, name: record.display_name || record.node_id,
      status: { state: "removed", tone: "idle", label: "Removed",
        detail: record.removed_by ? `by ${record.removed_by}` : null, sentence: "was removed from the network" },
      heard: null, patients: null, position: null, of: chain.length, inChain: false, removable: false,
      readmittable: true, round: null,
    });
  }
  return rows;
}

// A status with when it was last heard, as one phrase for the table: "Online (last heard 3 s ago)".
export function rowStatusText(row) {
  const st = row.status;
  const detail = st.detail || row.heard;
  return detail ? `${st.label} (${detail})` : st.label;
}

// The active (still usable) invites from GET /api/admin/join-codes, newest first: { code_id, created_by,
// created_at, expires_at }. listing is null while it loads.
export function openInvites(listing) {
  return (listing?.codes || []).filter((c) => c.state === "active")
    .sort((a, b) => (b.created_at || 0) - (a.created_at || 0));
}

// "Expires today at 16:20" / "Expires 18 Dec at 16:20" for an invite's expiry (epoch seconds), against now (ms).
export function expiresText(expiresAt, now = Date.now()) {
  if (expiresAt == null) return "No expiry recorded";
  const at = new Date(expiresAt * 1000);
  const today = new Date(now);
  const sameDay = at.getFullYear() === today.getFullYear() && at.getMonth() === today.getMonth()
    && at.getDate() === today.getDate();
  const day = sameDay ? "today" : at.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  return `Expires ${day} at ${clockTime(at.getTime())}`;
}

// The three tiles: [{ key, label, value, detail, loading }]. Ready to train counts the online members that report
// usable patient data (a hospital's node refuses to start on data it cannot use, so a count means it is usable).
// invites: the open invites, or null while the list loads, or undefined when it could not be loaded.
export function networkTiles(snapshot, invites) {
  const chain = chainHospitals(snapshot);
  const online = onlineHospitals(snapshot);
  const ready = online.filter((n) => (n.patients || 0) > 0);
  const missing = chain.length - online.length;
  return [
    { key: "online", label: "Online now", value: `${online.length} of ${chain.length}`,
      detail: chain.length === 0 ? "No hospitals yet" : missing ? `${missing} not online` : "Every hospital is online" },
    { key: "ready", label: "Ready to train", value: String(ready.length),
      detail: ready.length === 1 ? "online with its data ready" : "online with their data ready" },
    { key: "invites", label: "Open invites", loading: invites === null,
      value: invites === undefined ? "Not known" : String(invites?.length ?? 0),
      detail: invites === undefined ? "The invite list didn't load" : "not used yet" },
  ];
}

// The training-order diagram: the chain in order, each with a short status, and the links between neighbours.
// A link is "down" (drawn dashed orange) when either end is not online: updates can't pass along it.
export function trainingOrder(snapshot) {
  const now = snapshotTime(snapshot);
  const members = chainHospitals(snapshot).map((n, i) => {
    const st = memberStatus(n, now);
    return { node_id: n.node_id, name: name(n), position: i + 1, state: st.state, tone: st.tone,
      label: st.state === "online" ? "Online" : st.state === "reconnecting" ? `Reconnecting (${st.detail})`
        : st.state === "not-connected" ? "Not connected yet" : st.label };
  });
  const links = members.slice(1).map((b, i) => {
    const a = members[i];
    return { from: a.node_id, to: b.node_id, down: a.state !== "online" || b.state !== "online" };
  });
  return { members, links };
}

// What removing a member does, in words, for the Remove dialog: { name, bridge, after, lines }.
// bridge: the neighbours that start exchanging updates with each other (or the one that becomes an end); after: the
// same, once it has happened, for the notice that says the removal is done.
// A kit hospital is kept out by the directory until the organiser re-admits it; an enrolled one is forgotten, and
// needs a new invite (directory/app.py remove_member).
export function removeConsequences(snapshot, nodeId, username) {
  const chain = chainHospitals(snapshot);
  const i = chain.findIndex((n) => n.node_id === nodeId);
  const who = i >= 0 ? name(chain[i]) : nodeId;
  const before = i > 0 ? chain[i - 1] : null;
  const after = i >= 0 && i < chain.length - 1 ? chain[i + 1] : null;
  let bridge;
  let done;
  if (before && after) {
    bridge = `${name(before)} and ${name(after)} will exchange updates with each other instead.`;
    done = `${name(before)} and ${name(after)} now exchange updates with each other.`;
  } else if (before || after) {
    bridge = `${name(before || after)} becomes the ${before ? "last" : "first"} in the training order.`;
    done = `${name(before || after)} is now the ${before ? "last" : "first"} in the training order.`;
  } else {
    bridge = "No other hospital is in the training order.";
    done = bridge;
  }
  const comeBack = onRecord(snapshot, nodeId)?.enrolled ? "To come back it needs a new invite."
    : "It stays out, even if its computer starts again, until you re-admit it here.";
  const run = snapshot?.run;
  const lines = [
    bridge,
    `${who} keeps its own data and any model it has already received. ${comeBack}`,
    runActive(snapshot) ? `Run ${run.run_id} carries on without ${who}.` : null,
    `This is recorded in the activity log under your name${username ? ` (${username})` : ""}.`,
  ].filter(Boolean);
  return { name: who, bridge, after: done, lines };
}

// The notice once removals are done (each hospital out of the training order): [{ name, after }] from
// removeConsequences, said for each hospital, so an end hospital is never said to have two neighbours.
export function removalDoneNotice(done) {
  return done.map((d) => `${d.name} is out of the network.${d.after ? ` ${d.after}` : ""}`).join(" ");
}

// What re-admitting a removed hospital does, in words, for its confirm dialog: { name, lines }.
export function readmitConsequences(snapshot, nodeId, username) {
  const record = onRecord(snapshot, nodeId);
  const node = (snapshot?.nodes || []).find((n) => n.node_id === nodeId);
  const who = record?.display_name || name(node) || nodeId;
  return {
    name: who,
    lines: [
      `${who} was removed${record?.removed_by ? ` by ${record.removed_by}` : ""}. Until now the hub has turned it away.`,
      `Once re-admitted, it rejoins the training order the next time its computer connects to the hub. If it is `
        + "running now, that takes about 15 seconds.",
      runActive(snapshot) ? `Run ${snapshot.run.run_id} is in progress: ${who} joins at the end of the training order.`
        : null,
      `This is recorded in the activity log under your name${username ? ` (${username})` : ""}.`,
    ].filter(Boolean),
  };
}

// The attention banner over the table, or null when nothing needs attention: { title, more (the other items),
// remove (the first member that is not online: the banner offers to remove it), runs (offer Go to Runs) }.
// Items that point at the Network tab itself carry no link: the table is right there.
export function attentionBanner(snapshot) {
  const items = attention(snapshot).map((i) => (i.to === "/app/network" ? { ...i, to: null } : i));
  if (!items.length) return null;
  const now = snapshotTime(snapshot);
  const down = chainHospitals(snapshot).filter((n) => n.status !== "alive");
  const first = down[0] || null;
  return {
    title: items[0].text, to: items[0].to, more: items.slice(1),
    remove: first ? { node_id: first.node_id, name: name(first), state: memberStatus(first, now).state } : null,
    runs: down.length > 0,
  };
}

// The line that says the page shows old data because the live connection is gone, or null when it is live.
export function staleNote(snapshot, connection) {
  if (!snapshot || connection === "live") return null;
  return `Lost the live connection to your hub. Showing what it last sent, at ${clockTime(snapshotTime(snapshot))}. `
    + "This reconnects by itself.";
}
