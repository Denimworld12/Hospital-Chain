// The run history behind GET /api/runs, by READING Postgres: the runs table (one row per run, written by the node
// that started it) and the run events every hospital writes to its own audit log. The snapshot carries only the
// newest run (snapshot.js); this lists the recent ones with how each ended, for the Runs tab.
//
// How a run ended comes from the hospitals' own audit events (node/runner.py, node/qgadmm/scheduler.py):
//   - run_completed: the run finished (with converged: true, the hospitals agreed; consensus_detected says when);
//   - run_ended_without_consensus: it ended without agreement, at its round limit or (detail.ended "wait limit",
//     the run-wait engine) after waiting too long in total for a member that stopped answering;
//   - run_stopped: the organiser stopped it; run_failed: it broke on a hospital;
//   - run_start_forced: it was started past members that were not online, by whom;
//   - run_waiting / run_wait_ended: it held for a member that stopped answering, and how that wait ended
//     (outcome "removed": the organiser removed the member and the run went on without it).
// Only names, rounds, times and outcomes are read: never a hospital's scores, metrics or weights.
//
// runHistory() is the pure part, unit-tested in runs.test.js; listRuns() only runs the queries.

export const RUN_EVENTS = [
  "run_started", "run_completed", "run_ended_without_consensus", "run_stopped", "run_failed", "run_start_forced",
  "consensus_detected", "run_waiting", "run_wait_ended",
];

// The newest runs to list.
export const RUNS_LIMIT = Number(process.env.RUNS_LIMIT || 50);

// The run-wait engine's word for a run that ended after waiting too long (node/runner.py WAIT_LIMIT).
const WAIT_LIMIT = "wait limit";

const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const maxOf = (values) => {
  const v = values.map(num).filter((x) => x != null);
  return v.length ? Math.max(...v) : null;
};
const minOf = (values) => {
  const v = values.map(num).filter((x) => x != null);
  return v.length ? Math.min(...v) : null;
};
const iso = (ts) => (ts == null ? null : new Date(ts).toISOString());
const uniq = (list) => [...new Set(list.filter(Boolean))];

// One run's events, made into how it ended. `nameOf(id)` gives a hospital's display name.
function runFrom(run, events, nameOf) {
  const of = (kind) => events.filter((e) => e.event === kind);
  const who = (ids) => uniq(ids).sort().map((id) => ({ node_id: id, display_name: nameOf(id) }));
  const ended = [...of("run_completed"), ...of("run_ended_without_consensus"), ...of("run_stopped"), ...of("run_failed")];

  const forcedRow = of("run_start_forced")[0];
  const forced = forcedRow ? {
    by: forcedRow.detail?.forced_by || null,
    at: iso(forcedRow.ts),
    past: (Array.isArray(forcedRow.detail?.stale) ? forcedRow.detail.stale : [])
      .map((m) => ({ node_id: m.node_id, display_name: m.display_name || nameOf(m.node_id) })),
  } : null;

  // the waits the run-wait engine recorded: whom it waited for, and whom the organiser removed while it waited
  const waitedFor = who(of("run_waiting").flatMap((e) => (Array.isArray(e.detail?.for) ? e.detail.for : [])));
  const removed = who(of("run_wait_ended").filter((e) => e.detail?.outcome === "removed")
    .flatMap((e) => (Array.isArray(e.detail?.removed) ? e.detail.removed : [])));

  const waitLimit = of("run_ended_without_consensus").filter((e) => e.detail?.ended === WAIT_LIMIT);
  const converged = minOf([
    ...of("consensus_detected").map((e) => e.detail?.converged_round),
    ...of("run_completed").map((e) => e.detail?.converged_round),
  ]);

  // the most telling outcome any hospital recorded: waiting too long ends the run for everyone; then the organiser's
  // stop; then a failure; then the round limit without agreement; then a finish
  let result = "unfinished";
  let reason = null;
  if (waitLimit.length) {
    result = "no-agreement";
    const d = waitLimit[0].detail || {};
    reason = {
      kind: "wait-limit",
      waiting_for: who(waitLimit.flatMap((e) => (Array.isArray(e.detail?.waiting_for) ? e.detail.waiting_for : []))),
      waited_s: maxOf(waitLimit.map((e) => e.detail?.waited_s)),
      wait_limit_s: num(d.wait_limit_s),
    };
  } else if (of("run_stopped").length) {
    result = "stopped";
    // a stop while the run waited: the wait it closed says for whom
    const open = of("run_wait_ended").filter((e) => e.detail?.outcome === "ended");
    reason = { kind: "stopped", while_waiting_for: who(open.flatMap((e) => e.detail?.waited_for || [])) };
  } else if (of("run_failed").length) {
    result = "failed";
    reason = { kind: "failed", error: of("run_failed")[0].detail?.error || null };
  } else if (of("run_ended_without_consensus").length) {
    result = "no-agreement";
    reason = { kind: "round-limit" };
  } else if (of("run_completed").length) {
    const agreed = converged != null || of("run_completed").some((e) => e.detail?.converged === true);
    result = agreed ? "agreed" : "completed";
  }

  return {
    run_id: run.run_id,
    started_at: iso(run.started_at),
    engine: run.engine,
    total_rounds: run.total_rounds,
    initiated_by: run.initiated_by,
    result,
    reason,
    ended_at: ended.length ? iso(ended.map((e) => new Date(e.ts).getTime()).reduce((a, b) => Math.max(a, b))) : null,
    ended_round: maxOf(ended.map((e) => e.round)),
    converged_round: converged,
    forced,
    waited_for: waitedFor,
    removed,
  };
}

// The listed runs, newest first. `runs` are rows of the runs table, `events` the RUN_EVENTS rows of audit_logs for
// those runs (oldest first), `names` maps a node id to its display name (the nodes table).
export function runHistory(runs, events, names = {}) {
  const nameOf = (id) => names[id] || id;
  const byRun = new Map();
  for (const e of events) {
    if (!byRun.has(e.run_id)) byRun.set(e.run_id, []);
    byRun.get(e.run_id).push(e);
  }
  return [...runs]
    .sort((a, b) => new Date(b.started_at).getTime() - new Date(a.started_at).getTime())
    .map((run) => runFrom(run, byRun.get(run.run_id) || [], nameOf));
}

export async function listRuns(pool, limit = RUNS_LIMIT) {
  const runsRes = await pool.query(
    `SELECT run_id, total_rounds, engine, initiated_by, started_at FROM runs ORDER BY started_at DESC LIMIT $1`,
    [limit],
  );
  const runs = runsRes.rows;
  if (!runs.length) return { runs: [] };
  const eventsRes = await pool.query(
    `SELECT run_id, node_id, event, round, ts, detail FROM audit_logs
      WHERE run_id = ANY($1) AND event = ANY($2) ORDER BY id`,
    [runs.map((r) => r.run_id), RUN_EVENTS],
  );
  const namesRes = await pool.query(`SELECT node_id, display_name FROM nodes`);
  const names = Object.fromEntries(namesRes.rows.map((n) => [n.node_id, n.display_name || n.node_id]));
  return { runs: runHistory(runs, eventsRes.rows, names) };
}
