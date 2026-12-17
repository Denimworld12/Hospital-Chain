// The consensus model card: what the hospitals trained together. Each node's GET /model gives its weights, the
// run and round they come from, and their score on that hospital's own held-out patients (never the patients).
// At consensus every hospital holds the same model, so the card shows their mean and how far apart they still are.
// `get(node)` fetches one node's /model and resolves to its JSON (or throws).

export async function consensusModel(nodes, get) {
  const answers = await Promise.all(nodes.map(async (node) => {
    try {
      return { node, model: await get(node) };
    } catch (err) {
      return { node, error: err.message };
    }
  }));
  const models = answers.filter((a) => a.model && Array.isArray(a.model.weights)).map((a) => a.model);
  const unreachable = answers.filter((a) => !a.model).map((a) => ({ node_id: a.node.node_id, detail: a.error }));
  if (!models.length) return { available: false, hospitals: 0, unreachable };
  // the run most hospitals are on (a hospital that just joined may still be on none)
  const runs = new Map();
  for (const m of models) if (m.run_id) runs.set(m.run_id, (runs.get(m.run_id) || 0) + 1);
  const runId = [...runs.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
  const onRun = models.filter((m) => m.run_id === runId);
  const same = onRun.filter((m) => m.weights.length === onRun[0]?.weights.length);
  if (!runId || !same.length) {
    return { available: false, hospitals: models.length, run_id: null, unreachable };
  }
  const d = same[0].weights.length;
  const mean = Array.from({ length: d }, (_, i) => same.reduce((s, m) => s + m.weights[i], 0) / same.length);
  const spread = Math.max(...same.map((m) => Math.hypot(...m.weights.map((w, i) => w - mean[i]))));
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
  return {
    available: true,
    run_id: runId,
    run_state: ended ? "ended_without_consensus" : same[0].run_state,
    engine: same[0].engine,
    round: rounds.length ? Math.min(...rounds) : null,
    converged_round: ended ? null : same.map((m) => m.converged_round).find((r) => r != null) ?? null,
    hospitals: same.length,
    features: same[0].features || [],
    weights: mean,
    max_distance: spread,
    held_out: { auc: weighted("auc"), accuracy: weighted("accuracy"), loss: weighted("loss"), n_test: nTest },
    per_hospital: same.map((m) => ({ node_id: m.node_id, display_name: m.display_name, round: m.round,
                                     held_out: m.held_out })),
    unreachable,
  };
}
