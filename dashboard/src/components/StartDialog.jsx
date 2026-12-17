import { useEffect, useState } from "react";
import { Button, Checkbox, Dialog } from "../ui/index.js";
import { configuredEngines, offerStartAnyway, onlineHospitals, startReadiness } from "../overview.js";
import { listed, startAnywayWithout } from "../runs.js";
import { control } from "../useSnapshot.js";

// The Start dialog (design screen O2a). Two forms:
//   - Start a run: what will run (the model the hospitals were set up with, the hospitals, the round limit), then
//     Start run.
//   - Start anyway: when a hospital is not online (the snapshot shows it, or the server's 409 said so with
//     force_available), the dialog names who the run goes without and what that costs, asks for an explicit
//     acknowledgement, and says the start is recorded under the organiser's name. Start anyway is never the
//     primary button, and it stays disabled until the box is ticked.
// The guard and the force path are the server's, unchanged (server/relay.js): only a press of Start anyway sends
// { force: true }, and the node that takes it writes run_start_forced to its audit log.
export default function StartDialog({ open, snapshot, connection, onClose }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [understood, setUnderstood] = useState(false);
  // the server can refuse a start the snapshot did not yet show a reason for (a member went quiet between pushes):
  // its 409 says whether Start anyway may override it, and whom it named
  const [serverForceable, setServerForceable] = useState(false);
  const [serverStale, setServerStale] = useState([]);

  useEffect(() => {
    if (!open) return;
    setMessage("");
    setUnderstood(false);
    setServerForceable(false);
    setServerStale([]);
  }, [open]);

  const ready = startReadiness(snapshot, connection);
  const anyway = offerStartAnyway(ready, serverForceable);
  const online = onlineHospitals(snapshot);
  const engines = configuredEngines(snapshot);
  const without = startAnywayWithout(snapshot, serverStale);
  const who = without.length ? listed(without.map((n) => n.display_name)) : "the hospitals that are not online";
  const it = without.length === 1 ? "it" : "them";

  const start = async (force = false) => {
    setBusy(true);
    setMessage("");
    try {
      // no round count: each node runs its configured training.rounds (config/*.yaml)
      const res = await control("start", force ? { force: true } : {});
      if (res.ok) onClose();
      else {
        setMessage(res.detail || res.error || "The hospitals refused the request. Nothing was started.");
        setServerForceable(res.force_available === true);
        setServerStale(Array.isArray(res.stale) ? res.stale : []);
      }
    } catch {
      setMessage("Could not reach the hub. Nothing was started; try again in a moment.");
    } finally {
      setBusy(false);
    }
  };

  if (anyway) {
    return (
      <Dialog open={open} onClose={onClose} alert data-testid="start-dialog" data-mode="anyway"
        title={`Start without ${who}?`}
        actions={<>
          <Button variant="quiet" onClick={onClose}>Cancel</Button>
          <Button variant="secondary" onClick={() => start(true)} disabled={!understood} busy={busy}
            aria-describedby="start-anyway-record" data-testid="start-force">
            {busy ? "Starting..." : "Start anyway"}
          </Button>
        </>}>
        <ul className="start-dialog__without" data-testid="start-without">
          {without.map((n) => (
            <li key={n.node_id}>{n.display_name}{n.status ? `: ${n.status}` : ""}</li>
          ))}
        </ul>
        <p data-testid="start-force-note">
          A run started now waits for {it} at every round, and will most likely end without agreement. The other
          hospitals spend that time training without {it}.
        </p>
        <Checkbox checked={understood} onChange={(e) => setUnderstood(e.target.checked)} data-testid="start-understand"
          label={`I understand the run will most likely end without agreement, and that ${who} will not take part.`} />
        <p className="start-dialog__record" id="start-anyway-record">
          This start is recorded in the activity log with your name, the time, and which
          {without.length === 1 ? " hospital was" : " hospitals were"} not online.
        </p>
        {message && <p className="start-dialog__message" role="status">{message}</p>}
      </Dialog>
    );
  }

  return (
    <Dialog open={open} onClose={onClose} data-testid="start-dialog" data-mode="start" title="Start a training run"
      actions={<>
        <Button variant="quiet" onClick={onClose}>Cancel</Button>
        <Button variant="primary" onClick={() => start()} disabled={!ready.ok} busy={busy}
          aria-describedby={ready.ok ? undefined : "start-dialog-reason"} data-testid="start-confirm">
          {busy ? "Starting..." : "Start run"}
        </Button>
      </>}>
      <dl className="start-dialog__facts">
        <div>
          <dt>Model</dt>
          <dd data-testid="start-engines">
            {engines.length === 1 ? engines[0] : engines.length > 1 ? `Different engines: ${engines.join(", ")}`
              : "No hospital is online to report one."}
            <span className="start-dialog__note">
              Every hospital trains the model it was set up with. Choosing the model for a run arrives in a later update.
            </span>
          </dd>
        </div>
        <div>
          <dt>Hospitals</dt>
          <dd data-testid="start-hospitals">
            {online.length ? `${online.length} online: ${listed(online.map((n) => n.display_name || n.node_id))}`
              : "No hospital is online."}
          </dd>
        </div>
        <div>
          <dt>Round limit</dt>
          <dd>
            Each hospital&apos;s configured limit. The run stops earlier once the hospitals agree on one model.
          </dd>
        </div>
      </dl>
      {!ready.ok && <p className="start-dialog__message" id="start-dialog-reason">{ready.reason}</p>}
      {message && <p className="start-dialog__message" role="status">{message}</p>}
    </Dialog>
  );
}
