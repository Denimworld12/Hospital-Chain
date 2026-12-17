import { useEffect, useState } from "react";
import { notAuthorized } from "../auth.js";
import { useReadOnly } from "../capabilities.js";
import { Eyebrow, Pill } from "./ui.jsx";
import { runStateLabel } from "../overview.js";

const pct = (v) => (v == null ? "-" : `${Math.round(v * 100)}%`);
const num = (v, digits = 3) => (v == null ? "-" : Number(v).toFixed(digits));

// The model the hospitals trained together (each node's GET /model, averaged by server/model.js): the run and
// round it comes from, how far apart the hospitals' copies still are, and its score on their held-out patients.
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

  const top = card?.available
    ? card.features.map((f, i) => ({ f, w: card.weights[i] })).filter((x) => x.f !== "intercept")
        .sort((a, b) => Math.abs(b.w) - Math.abs(a.w)).slice(0, 5)
    : [];
  return (
    <div className="consensus" data-testid="consensus-model">
      <Eyebrow>The model the hospitals trained together</Eyebrow>
      <div className="card consensus__card">
        <div className="consensus__head">
          <h3 className="consensus__title">Consensus model</h3>
          {card?.available && card.converged_round != null && card.run_state !== "ended_without_consensus" && (
            <Pill className="status-pill--sage">Consensus at round {card.converged_round}</Pill>
          )}
          {card?.available && card.run_state === "ended_without_consensus" && (
            <Pill className="status-pill--orange" data-testid="consensus-model-no-agreement">Ended without agreement</Pill>
          )}
        </div>
        {card?.available ? (
          <>
            <p className="consensus__meta" data-testid="consensus-model-meta">
              Run {card.run_id}, round {card.round ?? "-"} ({runStateLabel(card.run_state)}), from {card.hospitals} hospital
              {card.hospitals === 1 ? "" : "s"}. The hospitals' copies are at most <strong>{num(card.max_distance, 4)}</strong>{" "}
              apart (Euclidean distance from their mean).
              {card.run_state === "ended_without_consensus" && (
                <> The run used up its rounds before they agreed, so this is an average of models that still differ,
                not one shared model.</>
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
              Each hospital serves its copy at <code>GET /model</code>.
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
