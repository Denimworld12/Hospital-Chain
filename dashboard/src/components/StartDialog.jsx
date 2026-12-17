import { useEffect, useRef, useState } from "react";
import { EngineChip, PillButton } from "./ui.jsx";
import { configuredEngines, downHospitals, offerStartAnyway, onlineHospitals, startReadiness } from "../overview.js";
import { memberStatus, snapshotTime, statusText } from "../memberStatus.js";
import { control } from "../useSnapshot.js";

// "Start a training run": what will run (the engine, the hospitals) before anything starts. The engine is the
// one every hospital's config sets (`engine:` and `bits:` in config/*.yaml): a node cannot switch engines
// mid-network, so the dialog shows the choice the network made instead of offering one it would refuse.
export default function StartDialog({ open, snapshot, connection, onClose }) {
  const ref = useRef(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  // the server can refuse a start the snapshot did not yet show a reason for (a member went stale between pushes):
  // its 409 says whether Start anyway may override it
  const [serverForceable, setServerForceable] = useState(false);
  const [serverStale, setServerStale] = useState([]);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      setMessage("");
      setServerForceable(false);
      setServerStale([]);
      dialog.showModal();
    }
    if (!open && dialog.open) dialog.close();
  }, [open]);

  const ready = startReadiness(snapshot, connection);
  const online = onlineHospitals(snapshot);
  // what the online hospitals report now, not the last run's engine (the config may have changed since)
  const engines = configuredEngines(snapshot);
  const down = downHospitals(snapshot);
  const now = snapshotTime(snapshot);
  // who Start anyway goes ahead without: the snapshot's hospitals not online, else the ones the server's 409 named
  const missingList = (down.length ? down : serverStale).map((n) => n.display_name || n.node_id);
  const missing = missingList.length ? missingList.join(", ") : "the hospitals that are not online";
  const missingPronoun = missingList.length === 1 ? "it" : "them";

  // force: start although a chain member is not online (the server refuses that start otherwise, RV-U7)
  const start = async (force = false) => {
    setBusy(true);
    setMessage("");
    try {
      // no round count: each node runs its configured training.rounds (config/*.yaml)
      const res = await control("start", force ? { force: true } : {});
      if (res.ok) onClose();
      else {
        setMessage(res.detail || res.error || "The nodes refused the request.");
        setServerForceable(res.force_available === true);
        setServerStale(Array.isArray(res.stale) ? res.stale : []);
      }
    } catch {
      setMessage("Could not reach the dashboard server.");
    } finally {
      setBusy(false);
    }
  };

  return (
    // Escape fires "cancel", which closes the dialog: keep React's state in step
    <dialog ref={ref} className="start-dialog card" aria-labelledby="start-dialog-title" onCancel={onClose}
      data-testid="start-dialog">
      <h2 id="start-dialog-title" className="heading start-dialog__title">Start a training run</h2>
      <section className="start-dialog__row">
        <p className="eyebrow">Engine</p>
        {engines.length === 1 && <EngineChip label={engines[0]} />}
        {engines.length > 1 && (
          <p className="start-dialog__who" data-testid="start-engines">Different engines: {engines.join(", ")}</p>
        )}
        {engines.length === 0 && <p className="start-dialog__who">No hospital is online to report one.</p>}
        <p className="note">
          Every hospital trains with the engine its config sets (<code>engine:</code> and <code>bits:</code> in
          {" "}<code>config/*.yaml</code>). To compare another, change it on every node and restart them.
        </p>
      </section>
      <section className="start-dialog__row">
        <p className="eyebrow">Hospitals ({online.length} online)</p>
        <p className="start-dialog__who" data-testid="start-hospitals">
          {online.length ? online.map((n) => n.display_name || n.node_id).join(" - ") : "No hospital is online."}
          {down.length > 0 && (
            <span className="start-dialog__down">
              {" "}(not online: {down.map((n) => `${n.display_name || n.node_id}, ${statusText(memberStatus(n, now))}`)
                .join("; ")})
            </span>
          )}
        </p>
        <p className="note">
          Each trains on its own patients and sends compressed updates to its neighbours only. The run stops at its
          configured round limit, or earlier once the hospitals agree on one model.
        </p>
      </section>
      {!ready.ok && <p className="start-dialog__reason" id="start-dialog-reason">{ready.reason}</p>}
      {offerStartAnyway(ready, serverForceable) && (
        <p className="note" data-testid="start-force-note">
          Start anyway begins the run now, without {missing}. It waits for {missingPronoun} at every round and will
          most likely end without agreement. It is recorded under your name in the activity log.
        </p>
      )}
      {message && <p className="start-dialog__reason" role="status">{message}</p>}
      <div className="start-dialog__actions">
        <PillButton variant="secondary" onClick={onClose}>Cancel</PillButton>
        {offerStartAnyway(ready, serverForceable) && (
          <PillButton variant="secondary" onClick={() => start(true)} disabled={busy} data-testid="start-force">
            Start anyway
          </PillButton>
        )}
        <PillButton variant="primary" onClick={() => start()} disabled={busy || !ready.ok}
          aria-describedby={ready.ok ? undefined : "start-dialog-reason"} data-testid="start-confirm">
          {busy ? "Starting..." : "Start training"}
        </PillButton>
      </div>
    </dialog>
  );
}
