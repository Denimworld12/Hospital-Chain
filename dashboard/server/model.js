// The consensus model card: what the hospitals trained together. The hub never asks for a hospital's model while a
// run is on. Each node's GET /model gives only numbers: the run and round, its residual and convergence, and the
// score of its current weights on its own held-out patients (never the patients).
//
// Weights reach the hub only at the end, from one hospital: when EVERY hospital in the chain answers, is on the run,
// reports `completed` at consensus by its own state, and all stopped on the same round, the card sends one hospital
// the organiser's release (POST /model/release) and reads its agreed model (GET /model?weights=true). A lone hospital
// that stopped early (for example one a forging neighbour talked into it) is never asked. The final model is kept
// per run, so it is fetched once per dashboard server, and nothing is averaged.
//
// A node from before this change (no `model_api` 2 on /status) sends its weights on every GET /model, so the card
// never calls /model on it: it reads that node's /status only (numbers, no weights).

export const MODEL_API = 2;

// The hospitals the all-done gate counts: every chain member, with no heartbeat filter, so a hospital that went quiet
// counts as unreachable (weights stay hidden) instead of dropping out of the count. A hospital that left writes its
// own row out of the chain; one the organiser removes (the directory's POST /admin/members/<id>/remove) is written out
// by the directory (node/db.py member_removed), which no hospital can send for another.
export const CHAIN_MEMBERS_SQL = "SELECT node_id, url FROM nodes WHERE in_chain IS NOT FALSE ORDER BY node_id";

// One node's status for the card. `fetchJson(node, path)` resolves to the node's JSON answer (or throws).
export async function nodeStatus(node, fetchJson) {
  const status = await fetchJson(node, "/status");
  if ((status.model_api || 0) >= MODEL_API) return fetchJson(node, "/model");
  return {
    node_id: status.node_id, display_name: status.display_name, engine: status.engine, run_id: status.run_id,
    run_state: status.run_state, round: status.current_round ?? null, converged_round: status.converged_round ?? null,
    max_residual: null, consensus: false, final: false, held_out: null, features: [], legacy: true,
  };
}

// `get(node)` resolves to one node's status (nodeStatus), `getFinal(node, runId)` releases and reads its final
// model; `finals` keeps the final model per run.
export async function consensusModel(nodes, get, getFinal, finals = new Map()) {
  const answers = await Promise.all(nodes.map(async (node) => {
    try {
      return { node, model: await get(node) };
    } catch (err) {
      return { node, error: err.message };
    }
  }));
  const models = answers.filter((a) => a.model).map((a) => ({ ...a.model, _node: a.node }));
  const unreachable = answers.filter((a) => !a.model).map((a) => ({ node_id: a.node.node_id, detail: a.error }));
  if (!models.length) return { available: false, hospitals: 0, unreachable };
  // the run most hospitals are on (a hospital that just joined may still be on none)
  const runs = new Map();
  for (const m of models) if (m.run_id) runs.set(m.run_id, (runs.get(m.run_id) || 0) + 1);
  const runId = [...runs.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
  const same = models.filter((m) => m.run_id === runId);
  if (!runId || !same.length) {
    return { available: false, hospitals: models.length, run_id: null, unreachable };
  }
  // held-out score: each hospital scores its own weights on its own held-out patients, weighted by their number
  const nTest = same.reduce((s, m) => s + (m.held_out?.n_test || 0), 0);
  const weighted = (key) => {
    const rows = same.filter((m) => m.held_out?.[key] != null && m.held_out?.n_test);
    const n = rows.reduce((s, m) => s + m.held_out.n_test, 0);
    return n ? rows.reduce((s, m) => s + m.held_out[key] * m.held_out.n_test, 0) / n : null;
  };
  const rounds = same.map((m) => m.round).filter((r) => r != null);
  // one hospital that ended without agreement means the copies never became one model (RV-U7): then no hospital's
  // consensus round counts either (a run whose agreement came in its last rounds can end split this way)
  const ended = same.some((m) => m.run_state === "ended_without_consensus");
  const residuals = same.map((m) => m.max_residual).filter((r) => r != null);
  // Every chain member (`nodes` is every hospital in the chain, a quiet one included) answered, is on this run,
  // finished it at consensus by its own state, and all stopped on the same round. Anything else, an unreachable
  // hospital or one on no run or another run included, keeps the weights hidden.
  const allDone = !unreachable.length && models.every((m) => m.run_id === runId)
    && same.every((m) => m.run_state === "completed" && m.consensus === true)
    && new Set(same.map((m) => m.round)).size === 1;
  const states = new Set(same.map((m) => m.run_state));
  const card = {
    available: true,
    run_id: runId,
    run_state: ended ? "ended_without_consensus" : states.size === 1 ? same[0].run_state : "mixed",
    engine: same[0].engine,
    round: rounds.length ? Math.min(...rounds) : null,
    converged_round: ended ? null : same.map((m) => m.converged_round).find((r) => r != null) ?? null,
    max_residual: residuals.length ? Math.max(...residuals) : null,
    hospitals: same.length,
    features: same.find((m) => !m.legacy)?.features || [],
    all_done: allDone,
    final: false,
    weights: null,
    final_from: null,
    held_out: { auc: weighted("auc"), accuracy: weighted("accuracy"), loss: weighted("loss"), n_test: nTest },
    per_hospital: same.map((m) => ({ node_id: m.node_id, display_name: m.display_name, round: m.round,
                                     run_state: m.run_state, max_residual: m.max_residual, held_out: m.held_out,
                                     legacy: !!m.legacy })),
    older_versions: same.filter((m) => m.legacy).map((m) => m.node_id),
    unreachable,
  };
  let fin = finals.get(runId); // released and read earlier, when every hospital was done: shown, never refetched
  const source = same.find((m) => !m.legacy);
  if (!fin && allDone && source && getFinal) {
    try {
      const got = await getFinal(source._node, runId);
      if (got?.run_id === runId && Array.isArray(got.weights)) {
        fin = { weights: got.weights, features: got.features || card.features,
                final_from: { node_id: got.node_id, display_name: got.display_name, held_out: got.held_out } };
        finals.set(runId, fin);
        if (finals.size > 20) finals.delete(finals.keys().next().value); // keep the latest runs only
      }
    } catch (err) {
      card.final_error = `${source.node_id}: ${err.message}`;
    }
  }
  if (fin) Object.assign(card, { final: true, ...fin });
  return card;
}
