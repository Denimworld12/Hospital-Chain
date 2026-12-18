// The Security tab's activity log: what happened in the network, read from audit_logs (the nodes, the directory and
// the observer write it; the dashboard only reads). The page turns each entry into a sentence (src/activity.js).
//
// Two things keep it readable:
//   - routine training traffic is left out: every received update, every snapshot served to a rejoining neighbour.
//     Those rows are what audit_logs mostly holds; they stay in the raw log (Download log), never in the sentences.
//   - one fact is one entry: a run start that every hospital logs is one "run started", and a refusal repeated every
//     round (a neighbour that cannot be reached, a refused check-in) is one entry with how many times it happened.
// It is read on demand (GET /api/activity, while the Security tab is open), not with every snapshot tick: it scans
// the whole log.

// Events that are routine traffic, not activity. A received update whose checksum did not match is not routine:
// it stays in (update_received with detail.verified false).
export const ROUTINE_EVENTS = ["snapshot_served", "snapshot_resync"];

// Facts about the whole network that every member logs once: grouped across hospitals.
export const NETWORK_EVENTS = [
  "run_started", "run_start_forced", "run_paused", "run_resumed", "run_stopped", "run_completed",
  "consensus_detected", "membership_changed", "membership_equivocation", "stop_accepted",
  // a run held for an offline hospital (PR 52's run-wait engine): every waiting hospital logs it
  "run_waiting", "run_wait_ended",
  // a run that used its rounds, or its wait limit, without agreeing: every hospital logs it
  "run_ended_without_consensus",
];

// Things that repeat (every round, every check-in): grouped however often they happened, with the count and the
// rounds they span.
export const REPEATING_EVENTS = [
  "update_received", "update_rejected", "neighbour_unreachable", "round_degraded", "tls_pin_mismatch",
  "call_refused", "leave_refused", "proof_rejected", "membership_late", "membership_rejected", "rejoin_refused",
  "enroll_rejected", "snapshot_rejected",
];

export const ACTIVITY_ROWS = 60;
export const LOG_BATCH = 5000;

export const ACTIVITY_SQL = `
  SELECT MAX(id)::bigint AS id, MAX(ts) AS ts, MIN(ts) AS first_ts, event, (event = ANY($2::text[])) AS network, run_id, sender, receiver,
         MIN(round)::int AS first_round, MAX(round)::int AS round, COUNT(*)::int AS times,
         array_agg(DISTINCT node_id ORDER BY node_id) AS nodes,
         (array_agg(detail ORDER BY id DESC))[1] AS detail
    FROM audit_logs
   WHERE event <> ALL($1::text[])
     AND NOT (event = 'update_received' AND COALESCE(detail->>'verified', 'true') <> 'false')
   GROUP BY event, run_id, sender, receiver,
            CASE WHEN event = ANY($2::text[]) THEN NULL ELSE node_id END,
            CASE WHEN event = ANY($3::text[]) THEN NULL ELSE round END,
            COALESCE(detail->>'code_id', CASE WHEN event LIKE 'membership_%' THEN detail->>'epoch'
                                              WHEN event IN ('member_removed', 'leave_relayed') THEN detail->>'node_id' END)
   ORDER BY MAX(id) DESC
   LIMIT $4`;

// The newest activity entries, newest first.
export async function activityRows(pool, limit = ACTIVITY_ROWS) {
  const { rows } = await pool.query(ACTIVITY_SQL, [ROUTINE_EVENTS, NETWORK_EVENTS, REPEATING_EVENTS, limit]);
  return rows.map((r) => ({ ...r, id: Number(r.id) }));
}

export const LOG_COLUMNS = ["id", "ts", "node_id", "event", "run_id", "round", "sender", "receiver", "payload_bytes",
  "checksum", "detail"];

// One CSV field: quoted when it holds a comma, quote or line break; a value a spreadsheet would run as a formula
// (=, +, -, @ first) gets a leading apostrophe.
function field(value) {
  if (value == null) return "";
  let s = value instanceof Date ? value.toISOString() : typeof value === "object" ? JSON.stringify(value) : String(value);
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`;
  return /[",\r\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
}

// Every row of the raw log (routine traffic included), newest first, as CSV text in chunks, so a long log is never
// held in memory whole and never cut short: what Download log saves.
export async function* logCsvChunks(pool, batch = LOG_BATCH) {
  yield LOG_COLUMNS.join(",") + "\r\n";
  let before = null;
  for (;;) {
    const { rows } = await pool.query(
      `SELECT id, ts, node_id, event, run_id, round, sender, receiver, payload_bytes, checksum, detail
         FROM audit_logs WHERE ($1::bigint IS NULL OR id < $1) ORDER BY id DESC LIMIT $2`,
      [before, batch],
    );
    if (!rows.length) return;
    yield rows.map((r) => LOG_COLUMNS.map((c) => field(r[c])).join(",") + "\r\n").join("");
    if (rows.length < batch) return;
    before = rows[rows.length - 1].id;
  }
}
