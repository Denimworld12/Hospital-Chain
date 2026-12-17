// The consensus model card: what the hospitals trained together. The hub never holds a hospital's model while a
// run is on. Each node's GET /model gives only numbers: the run and round, its residual and convergence, and the
// score of its current weights on its own held-out patients (never the patients). Weights reach the hub once, at
// the end: when the run has finished at consensus (`final`), the card asks ONE hospital (the first that reports
// final) for the agreed model with `?weights=true`. No other hospital's weights are fetched and nothing is averaged.
// `get(node)` fetches one node's status from /model, `getFinal(node)` its final model; each resolves to JSON or throws.

export async function consensusModel(nodes, get, getFinal) {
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
  const card = {
    available: true,
    run_id: runId,
    run_state: ended ? "ended_without_consensus" : same[0].run_state,
    engine: same[0].engine,
    round: rounds.length ? Math.min(...rounds) : null,
    converged_round: ended ? null : same.map((m) => m.converged_round).find((r) => r != null) ?? null,
    max_residual: residuals.length ? Math.max(...residuals) : null,
    hospitals: same.length,
    features: same[0].features || [],
    final: false,
    weights: null,
    final_from: null,
    held_out: { auc: weighted("auc"), accuracy: weighted("accuracy"), loss: weighted("loss"), n_test: nTest },
    per_hospital: same.map((m) => ({ node_id: m.node_id, display_name: m.display_name, round: m.round,
                                     max_residual: m.max_residual, held_out: m.held_out })),
    unreachable,
  };
  const source = same.find((m) => m.final === true);
  if (ended || !source || !getFinal) return card;
  try {
    const fin = await getFinal(source._node);
    if (fin?.run_id === runId && Array.isArray(fin.weights)) {
      Object.assign(card, { final: true, weights: fin.weights, features: fin.features || card.features,
                            final_from: { node_id: fin.node_id, display_name: fin.display_name,
                                          held_out: fin.held_out } });
    }
  } catch (err) {
    card.final_error = `${source.node_id}: ${err.message}`;
  }
  return card;
}
