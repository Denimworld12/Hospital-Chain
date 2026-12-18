import { useEffect, useState } from "react";
import { notAuthorized } from "../auth.js";
import { useReadOnly } from "../capabilities.js";
import { Eyebrow, Pill } from "./ui.jsx";
import { runStateLabel } from "../overview.js";

const pct = (v) => (v == null ? "-" : `${Math.round(v * 100)}%`);
const num = (v, digits = 3) => (v == null ? "-" : Number(v).toFixed(digits));
// a residual as the residual chart writes it (3.67e-4): fixed digits would round a small gap to 0.0004 or 0.0000
const sci = (v) => (v == null ? "-" : Number(v).toExponential(2));

// The model the hospitals trained together (server/model.js). While a run is on the hub gets numbers only: the run
// and round, the largest residual between neighbours, and each hospital's score on its own held-out patients. The
// weights appear only after every hospital on the run finished at consensus, as one hospital's copy of the agreed
// model. The card says only what the numbers show: a run where some hospitals stopped and others still run is "mixed".
// In the read-only demo the card is the one recorded with the snapshot (`recorded`): it calls no /api.
export default function ConsensusModel({ runId, recorded = null }) {
  const readOnly = useReadOnly();
  const [fetched, setCard] = useState(null);
  const [error, setError] = useState("");
  const card = readOnly ? recorded : fetched;

  useEffect(() => {
    if (readOnly) return undefined;
    let live = true;
    const load = async () => {
      try {
        const res = await fetch("/api/model");
        if (notAuthorized(res)) return;
        const out = await res.json();
        if (!live) return;
        if (res.ok) {
          setCard(out);
          setError("");
        } else setError(out.detail || "Could not read the model.");
      } catch (err) {
        if (live) setError(err.message);
      }
    };
    load();
    const t = setInterval(load, 5000);
    return () => {
      live = false;
      clearInterval(t);
    };
  }, [runId, readOnly]);

  const top = card?.available && card.final === true && Array.isArray(card.weights)
    ? card.features.map((f, i) => ({ f, w: card.weights[i] })).filter((x) => x.f !== "intercept")
        .sort((a, b) => Math.abs(b.w) - Math.abs(a.w)).slice(0, 5)
    : [];
  return (
    <div className="consensus" data-testid="consensus-model">
      <Eyebrow>The model the hospitals trained together</Eyebrow>
      <div className="card consensus__card">
        <div className="consensus__head">
          <h3 className="consensus__title">Consensus model</h3>
          {card?.available && card.all_done && card.converged_round != null && (
            <Pill className="status-pill--sage">Consensus at round {card.converged_round}</Pill>
          )}
          {card?.available && card.run_state === "ended_without_consensus" && (
            <Pill className="status-pill--orange" data-testid="consensus-model-no-agreement">Ended without agreement</Pill>
          )}
        </div>
        {card?.available ? (
          <>
            <p className="consensus__meta" data-testid="consensus-model-meta">
              {readOnly ? "Run 1" : `Run ${card.run_id}`}, round {card.round ?? "-"} ({runStateLabel(card.run_state)}), from {card.hospitals} hospital
              {card.hospitals === 1 ? "" : "s"}. Largest {readOnly ? "gap" : "residual"} between neighbouring hospitals:{" "}
              <strong data-testid="consensus-model-residual">{sci(card.max_residual)}</strong>.
              {card.run_state === "ended_without_consensus" && (
                <> The run used up its rounds before they agreed, so there is no single shared model to show.</>
              )}
            </p>
            <dl className="node-card__stats">
              <div>
                <dt>Held-out AUC</dt>
                <dd data-testid="consensus-model-auc">{num(card.held_out.auc, 2)}</dd>
              </div>
              <div>
                <dt>Held-out accuracy</dt>
                <dd>{pct(card.held_out.accuracy)}</dd>
              </div>
              <div>
                <dt>Held-out patients</dt>
                <dd>{card.held_out.n_test}</dd>
              </div>
            </dl>
            <p className="consensus__meta">
              Each hospital scores its copy on its own held-out patients, which never leave it; the score here is
              their patient-weighted mean.{" "}
              {card.final ? (
                <>
                  The weights are {card.final_from?.display_name || card.final_from?.node_id}'s copy of the agreed
                  model, fetched from that one hospital after every hospital on the run finished at consensus.{" "}
                </>
              ) : readOnly && card.all_done && card.converged_round != null ? (
                // the demo keeps no model: say the run agreed, and why no weights follow
                <span data-testid="consensus-model-no-weights">
                  The hospitals agreed at round {card.converged_round}. The demo is a recording, so it shows no
                  model weights.{" "}
                </span>
              ) : (
                <span data-testid="consensus-model-no-weights">
                  The dashboard asks no hospital for its weights until every hospital on the run has finished at
                  consensus on the same round; then it shows one hospital's copy of the agreed model here.{" "}
                  {card.run_state === "mixed" && "Some hospitals have stopped while others still train, so no model is shown. "}
                  {card.older_versions?.length > 0 && (
                    <>
                      {card.older_versions.join(", ")} run{card.older_versions.length === 1 ? "s" : ""} an older
                      MedChain version: the dashboard reads only its status, and no final model is shown for this run.{" "}
                    </>
                  )}
                </span>
              )}
              {top.length > 0 && (
                <>
                  Largest weights:{" "}
                  {top.map((x, i) => (
                    <span key={x.f}>
                      {i > 0 && ", "}
                      <code>{x.f}</code> {x.w >= 0 ? "+" : ""}
                      {num(x.w, 2)}
                    </span>
                  ))}
                  .{" "}
                </>
              )}
            </p>
          </>
        ) : (
          <p className="note">
            {error || (card && card.hospitals === 0 ? "No hospital answered." : "No training run yet: start one to see the model here.")}
          </p>
        )}
        {card?.unreachable?.length > 0 && (
          <p className="note">Not heard from: {card.unreachable.map((u) => u.node_id).join(", ")}.</p>
        )}
      </div>
    </div>
  );
}
