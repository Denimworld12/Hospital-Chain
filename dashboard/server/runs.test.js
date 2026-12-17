// node --test: the run history behind GET /api/runs (server/runs.js): how each run ended, from the hospitals'
// own audit events, including the reasons the run-wait engine records (wait limit, stopped while waiting, a member
// removed while the run waited) and forced starts. Never a hospital's metrics.

import { test } from "node:test";
import assert from "node:assert/strict";
import { listRuns, RUN_EVENTS, runHistory, runsLimit } from "./runs.js";

const run = (id, started, extra = {}) => ({ run_id: id, total_rounds: 400, engine: "Q-GADMM b=2",
  initiated_by: "dashboard", started_at: new Date(started), ...extra });
const ev = (run_id, node_id, event, detail = {}, round = null, ts = "2026-12-17T10:30:00Z") =>
  ({ run_id, node_id, event, detail, round, ts: new Date(ts) });
const names = { a: "Harbour General", b: "St Mary's", c: "Northfield Clinic" };

test("runs are listed newest first, each with how it ended", () => {
  const runs = [run("r1", "2026-12-17T08:00:00Z"), run("r3", "2026-12-17T10:00:00Z"), run("r2", "2026-12-17T09:00:00Z")];
  const events = [
    ev("r1", "a", "consensus_detected", { converged_round: 212 }, 212),
    ev("r1", "a", "run_completed", { converged: true, converged_round: 212 }, 215, "2026-12-17T08:40:00Z"),
    ev("r1", "b", "run_completed", { converged: true, converged_round: 214 }, 215, "2026-12-17T08:41:00Z"),
    ev("r2", "a", "run_ended_without_consensus", { converged: false, ended: "round limit" }, 400),
  ];
  const out = runHistory(runs, events, names);
  assert.deepEqual(out.map((r) => r.run_id), ["r3", "r2", "r1"]);
  assert.equal(out[2].result, "agreed");
  assert.equal(out[2].converged_round, 212);
  assert.equal(out[2].ended_round, 215);
  assert.equal(out[2].ended_at, "2026-12-17T08:41:00.000Z");
  assert.equal(out[1].result, "no-agreement");
  assert.deepEqual(out[1].reason, { kind: "round-limit" });
  assert.equal(out[0].result, "unfinished");
  assert.equal(out[0].reason, null);
});

test("a run that ended at the run-wait engine's wait limit says for whom and how long it waited", () => {
  const events = [
    ev("r1", "a", "run_waiting", { for: ["b"], names: { b: "St Mary's" }, since: 1, wait_limit_s: 7200 }, 186),
    ev("r1", "a", "run_ended_without_consensus", { converged: false, ended: "wait limit", why: "waited 7200s",
      waiting_for: ["b"], waited_s: 7200.4, wait_limit_s: 7200, round: 186 }, 186),
    ev("r1", "c", "run_ended_without_consensus", { converged: false, ended: "wait limit",
      why: "a ended the run at its wait limit", waiting_for: [], waited_s: 7100, wait_limit_s: 7200 }, 186),
  ];
  const [out] = runHistory([run("r1", "2026-12-17T08:00:00Z")], events, names);
  assert.equal(out.result, "no-agreement");
  assert.deepEqual(out.reason, { kind: "wait-limit", waiting_for: [{ node_id: "b", display_name: "St Mary's" }],
    waited_s: 7200.4, wait_limit_s: 7200 });
  assert.deepEqual(out.waited_for, [{ node_id: "b", display_name: "St Mary's" }]);
});

test("a run the organiser stopped while it waited says whom it was waiting for", () => {
  const events = [
    ev("r1", "a", "run_waiting", { for: ["b"] }, 186),
    ev("r1", "a", "run_stopped", {}, 186),
    ev("r1", "a", "run_wait_ended", { waited_for: ["b"], outcome: "ended", how: "stopped" }, 186),
    ev("r1", "c", "run_stopped", {}, 186),
  ];
  const [out] = runHistory([run("r1", "2026-12-17T08:00:00Z")], events, names);
  assert.equal(out.result, "stopped");
  assert.deepEqual(out.reason, { kind: "stopped", while_waiting_for: [{ node_id: "b", display_name: "St Mary's" }] });
  assert.equal(out.ended_round, 186);
});

test("a member removed while the run waited is named, and the run's own end still counts", () => {
  const events = [
    ev("r1", "a", "run_waiting", { for: ["b"] }, 186),
    ev("r1", "a", "run_wait_ended", { waited_for: ["b"], outcome: "removed", removed: ["b"] }, 187),
    ev("r1", "c", "run_wait_ended", { waited_for: ["b"], outcome: "removed", removed: ["b"] }, 187),
    ev("r1", "a", "run_wait_ended", { waited_for: ["c"], outcome: "continued" }, 190),
    ev("r1", "a", "run_completed", { converged: true, converged_round: 250 }, 255),
  ];
  const [out] = runHistory([run("r1", "2026-12-17T08:00:00Z")], events, names);
  assert.equal(out.result, "agreed");
  assert.deepEqual(out.removed, [{ node_id: "b", display_name: "St Mary's" }]);
});

test("a forced start records who forced it past which hospitals", () => {
  const events = [ev("r1", "a", "run_start_forced", { forced_by: "arao",
    stale: [{ node_id: "b", display_name: "St Mary's", seconds_since_heartbeat: 900 }] }, null, "2026-12-17T08:00:01Z")];
  const [out] = runHistory([run("r1", "2026-12-17T08:00:00Z", { initiated_by: "dashboard (forced)" })], events, names);
  assert.deepEqual(out.forced, { by: "arao", at: "2026-12-17T08:00:01.000Z",
    past: [{ node_id: "b", display_name: "St Mary's" }] });
});

test("a run of an engine without agreement that used all its rounds is completed, not agreed", () => {
  const [out] = runHistory([run("r1", "2026-12-17T08:00:00Z", { engine: "naive gossip baseline" })],
    [ev("r1", "a", "run_completed", { engine: "naive gossip baseline", round: 20 }, 20)], names);
  assert.equal(out.result, "completed");
  assert.equal(out.converged_round, null);
});

test("a failure is reported with its error; it never reads as a finish", () => {
  const [out] = runHistory([run("r1", "2026-12-17T08:00:00Z")], [
    ev("r1", "a", "run_failed", { error: "disk full" }, 12),
    ev("r1", "b", "run_completed", {}, 400),
  ], names);
  assert.equal(out.result, "failed");
  assert.deepEqual(out.reason, { kind: "failed", error: "disk full" });
});

test("the history carries no hospital metrics, scores or weights", () => {
  const events = [ev("r1", "a", "run_completed", { converged: true, converged_round: 3, loss: 0.41, accuracy: 0.8,
    weights: [1, 2] }, 3)];
  const [out] = runHistory([run("r1", "2026-12-17T08:00:00Z")], events, names);
  const json = JSON.stringify(out);
  for (const word of ["loss", "accuracy", "weights", "0.41"]) assert.ok(!json.includes(word), word);
});

test("listRuns reads the newest runs, their run events and the hospitals' names", async () => {
  const calls = [];
  const pool = {
    query: async (sql, params) => {
      calls.push({ sql, params });
      if (sql.includes("FROM runs")) return { rows: [run("r1", "2026-12-17T08:00:00Z")] };
      if (sql.includes("FROM audit_logs")) return { rows: [ev("r1", "a", "run_stopped", {}, 5)] };
      return { rows: [{ node_id: "a", display_name: "Harbour General" }] };
    },
  };
  const out = await listRuns(pool, 10);
  assert.equal(out.runs.length, 1);
  assert.equal(out.runs[0].result, "stopped");
  assert.deepEqual(calls[0].params, [10]);
  assert.deepEqual(calls[1].params, [["r1"], RUN_EVENTS]);
  assert.ok(!calls.some((c) => /FROM metrics/i.test(c.sql)), "never reads the metrics table");
});

test("with no runs, listRuns asks nothing more", async () => {
  let n = 0;
  const out = await listRuns({ query: async () => { n += 1; return { rows: [] }; } });
  assert.deepEqual(out, { runs: [] });
  assert.equal(n, 1);
});

test("the wait limit outranks a stop: a run that ended for everyone at the limit reads as that", () => {
  const events = [
    ev("r1", "a", "run_stopped", {}, 186),
    ev("r1", "c", "run_ended_without_consensus", { ended: "wait limit", waiting_for: ["b"], wait_limit_s: 7200 }, 186),
  ];
  const [out] = runHistory([run("r1", "2026-12-17T08:00:00Z")], events, names);
  assert.equal(out.result, "no-agreement");
  assert.equal(out.reason.kind, "wait-limit");
});

test("malformed audit rows from a hospital lose their bad fields, never the history", () => {
  const events = [
    ev("r1", "a", "run_start_forced", { forced_by: { x: 1 }, stale: [null, 7, "b", { display_name: "no id" },
      { node_id: "b", display_name: { x: 1 } }] }),
    ev("r1", "a", "run_waiting", { for: [{ id: "b" }, null, "c"] }, 3),
    ev("r1", "a", "run_wait_ended", { outcome: "removed", removed: "b" }, 4),
    ev("r1", "a", "run_failed", { error: { code: 5 } }, 4, "not a date"),
    { run_id: "r1", node_id: "a", event: "run_stopped", detail: null, round: 4, ts: null },
    ev("r1", "a", "run_waiting", ["not", "an", "object"], 5),
    null,
  ];
  const [out] = runHistory([run("r1", "2026-12-17T08:00:00Z")], events, names);
  assert.deepEqual(out.forced.past, [{ node_id: "b", display_name: "St Mary's" }]);
  assert.equal(out.forced.by, null);
  assert.deepEqual(out.waited_for, [{ node_id: "c", display_name: "Northfield Clinic" }]);
  assert.deepEqual(out.removed, []);
  assert.equal(out.result, "stopped");
  assert.equal(out.ended_at, null, "no valid end time: none, not a crash");
  const failed = runHistory([run("r2", "2026-12-17T08:00:00Z")], [ev("r2", "a", "run_failed", { error: { code: 5 } }, 4)]);
  assert.deepEqual(failed[0].reason, { kind: "failed", error: '{"code":5}' }, "an error is always words");
});

test("a run whose events cannot be read at all is listed with no end, and the others still read", () => {
  const broken = { run_id: "r1", node_id: "a", event: "run_completed", round: 3, ts: new Date(),
    get detail() { throw new Error("bad row"); } };
  const out = runHistory([run("r1", "2026-12-17T08:00:00Z"), run("r2", "2026-12-17T09:00:00Z")],
    [broken, ev("r2", "a", "run_stopped", {}, 9)], names);
  assert.deepEqual(out.map((r) => [r.run_id, r.result]), [["r2", "stopped"], ["r1", "unfinished"]]);
  assert.equal(out[1].started_at, "2026-12-17T08:00:00.000Z");
});

test("a RUNS_LIMIT that is not a positive whole number falls back to 50", () => {
  assert.equal(runsLimit("20"), 20);
  for (const bad of [undefined, "", "abc", "0", "-3", "2.5"]) assert.equal(runsLimit(bad), 50, String(bad));
});
