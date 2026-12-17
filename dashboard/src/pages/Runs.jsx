import { useEffect, useState } from "react";
import { SectionHeading } from "../components/ui.jsx";
import { ResidualChart } from "../components/Charts.jsx";
import ConsensusModel from "../components/ConsensusModel.jsx";
import { Banner, Button, Card, Dialog, EmptyState, Skeleton, Status, Tag } from "../ui/index.js";
import { notAuthorized } from "../auth.js";
import { Link } from "../router.js";
import { control } from "../useSnapshot.js";
import { chainHospitals, configuredEngines, onlineHospitals, runActive, startReadiness } from "../overview.js";
import {
  agreementText, bytesText, finishedRun, historyTags, liveHospitals, runProgress, waitingNotice,
} from "../runs.js";

const NETWORK = "/app/network/nodes";
const INVITE = "/app/network/join-codes";

// The run history (GET /api/runs, server/runs.js), read again whenever the newest run starts or changes state, and
// every half minute besides (a hospital's end event can land after the state flips).
const HISTORY_EVERY_MS = 30000;
function useRunHistory(key) {
  const [state, setState] = useState({ runs: null, error: "" });
  useEffect(() => {
    let live = true;
    const load = async () => {
      try {
        const res = await fetch("/api/runs");
        if (notAuthorized(res)) return;
        const out = await res.json().catch(() => ({}));
        if (!live) return;
        if (res.ok) setState({ runs: Array.isArray(out.runs) ? out.runs : [], error: "" });
        else setState((s) => ({ ...s, error: out.detail || "The hub could not read the run history." }));
      } catch {
        if (live) setState((s) => ({ ...s, error: "Could not reach the hub to read the run history." }));
      }
    };
    load();
    const timer = setInterval(load, HISTORY_EVERY_MS);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [key]);
  return state;
}

// A button press relayed to the hospitals (pause, resume, stop), with the refusal in words.
function useControl() {
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const act = async (action) => {
    setBusy(action);
    setMessage("");
    try {
      const res = await control(action);
      if (!res.ok) setMessage(res.detail || res.error || "The hospitals refused the request. Nothing changed.");
      return res.ok;
    } catch {
      setMessage("Could not reach the hub. Nothing changed; try again in a moment.");
      return false;
    } finally {
      setBusy("");
    }
  };
  return { busy, message, act };
}

async function removeMember(id) {
  const res = await fetch(`/api/admin/members/${encodeURIComponent(id)}/remove`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
  });
  notAuthorized(res);
  const data = await res.json().catch(() => ({}));
  return { ok: res.ok, ...data };
}

// "Stop run": a confirmation, then the stop goes to every online hospital (server/relay.js stopAll).
function StopDialog({ open, runId, onClose, act, busy }) {
  return (
    <Dialog open={open} onClose={onClose} alert title={`Stop run ${runId}?`} data-testid="stop-dialog"
      actions={<>
        <Button variant="quiet" onClick={onClose}>Keep it running</Button>
        <Button variant="danger" busy={busy} onClick={async () => { if (await act("stop")) onClose(); }}
          data-testid="stop-confirm">Stop run</Button>
      </>}>
      <p>
        The run ends on every hospital now, without an agreed model. Every hospital keeps its data and the progress
        it made. The stop is recorded in the activity log.
      </p>
    </Dialog>
  );
}

// "Remove X and continue": the organiser takes a hospital that is gone out of the network; its neighbours bridge
// the gap and the waiting run goes on without it (the directory's remove, server/index.js adminRoute).
function RemoveDialog({ member, onClose }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => setMessage(""), [member]);
  const who = member?.display_name || member?.node_id || "";
  const remove = async () => {
    setBusy(true);
    setMessage("");
    try {
      const out = await removeMember(member.node_id);
      if (out.ok) onClose();
      else setMessage(out.detail || `The hub could not remove ${who}. Nothing was changed.`);
    } catch {
      setMessage("Could not reach the hub. Nothing was changed; try again in a moment.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={!!member} onClose={onClose} alert title={`Remove ${who} and continue?`} data-testid="remove-dialog"
      actions={<>
        <Button variant="quiet" onClick={onClose}>Cancel</Button>
        <Button variant="danger" busy={busy} onClick={remove} data-testid="remove-confirm">Remove {who}</Button>
      </>}>
      <p>
        {who} is taken out of the network. Its neighbours connect to each other instead, and the run continues
        without it. {who} keeps its data and any model it already received; to come back it needs a new invite.
        The removal is recorded under your name.
      </p>
      {message && <p className="start-dialog__message" role="status">{message}</p>}
    </Dialog>
  );
}

// The next run (design screen O2): what a run started now would use, and Start, or exactly why not.
function NextRun({ snapshot, connection, onStart }) {
  const ready = startReadiness(snapshot, connection);
  const online = onlineHospitals(snapshot);
  const chain = chainHospitals(snapshot);
  const engines = configuredEngines(snapshot);
  if (snapshot && !chain.length) {
    return (
      <Card data-testid="next-run" data-state="empty">
        <EmptyState title="No hospitals yet"
          action={<Link className="ui-btn ui-btn--primary" to={INVITE}>Invite a hospital</Link>}>
          <p>A run needs at least 2 hospitals online. Invite the first one; it appears on Network once it connects.</p>
        </EmptyState>
      </Card>
    );
  }
  const tooFew = snapshot && connection === "live" && online.length < 2;
  return (
    <Card title="Next run" data-testid="next-run" data-state={ready.ok ? "ready" : ready.forceable ? "offline" : "blocked"}
      lead="What a run started now would use."
      actions={!ready.ok && ready.forceable ? null : (
        <Button variant="primary" onClick={() => onStart()} disabled={!ready.ok}
          aria-describedby={ready.ok ? undefined : "next-run-reason"} data-testid="start-run">Start run</Button>
      )}>
      <dl className="runs-facts">
        <div><dt>Model</dt><dd>{engines.length ? engines.join(", ") : "-"}</dd></div>
        <div><dt>Hospitals online</dt><dd>{snapshot ? `${online.length} of ${chain.length}` : "-"}</dd></div>
        <div><dt>Round limit</dt><dd>Each hospital&apos;s configured limit, or earlier once they agree</dd></div>
      </dl>
      {!ready.ok && (
        <div className="runs-reason" data-testid="start-reason">
          <p id="next-run-reason">{ready.reason}</p>
          {ready.forceable && (
            <div className="runs-actions">
              <Button variant="primary" disabled aria-describedby="next-run-reason" data-testid="start-run">Start run</Button>
              <Link className="ui-btn ui-btn--quiet" to={NETWORK} data-testid="start-remove">Remove on Network...</Link>
              <Button variant="secondary" onClick={() => onStart()} data-testid="start-run-force">Start anyway...</Button>
            </div>
          )}
          {tooFew && <Link className="ui-btn ui-btn--quiet" to={INVITE}>Invite a hospital</Link>}
        </div>
      )}
    </Card>
  );
}

// The live run (design screen O3): progress, agreement, and each hospital's status only. No hospital's scores,
// curves or model appear here while the run is on.
function LiveRun({ snapshot, ctl, onStop, onRemove }) {
  const run = snapshot.run;
  const progress = runProgress(snapshot);
  const waiting = waitingNotice(run);
  const agreement = agreementText(snapshot);
  const c = snapshot.consensus;
  const paused = run.state === "paused";
  return (
    <>
      {waiting && (
        <Banner tone="attention" title={waiting.title} data-testid="run-waiting"
          actions={<>
            {waiting.members.map((m) => (
              <Button key={m.node_id} variant="secondary" size="sm" onClick={() => onRemove(m)}
                data-testid="waiting-remove">Remove {m.display_name} and continue...</Button>
            ))}
            <Button variant="danger" size="sm" onClick={onStop} data-testid="waiting-stop">Stop run</Button>
          </>}>
          <p>{waiting.body}</p>
        </Banner>
      )}
      <Card title={`Run ${run.run_id}`} data-testid="live-run" data-state={run.state}
        lead={paused ? `Paused at round ${progress.round} of up to ${progress.total}. It keeps its progress.`
          : `Round ${progress.round} of up to ${progress.total}.`}
        actions={<>
          {paused
            ? <Button variant="secondary" busy={ctl.busy === "resume"} onClick={() => ctl.act("resume")}>Resume</Button>
            : <Button variant="secondary" busy={ctl.busy === "pause"} onClick={() => ctl.act("pause")}>Pause</Button>}
          <Button variant="danger" onClick={onStop} data-testid="run-stop">Stop</Button>
        </>}>
        <div className="runs-progress" role="progressbar" aria-label="Rounds done" aria-valuemin={0}
          aria-valuemax={progress.total} aria-valuenow={progress.round}>
          <span style={{ width: `${progress.percent}%` }} />
        </div>
        {ctl.message && <p className="start-dialog__message" role="status">{ctl.message}</p>}
        <div className="runs-live-grid">
          <section aria-labelledby="live-hospitals">
            <h3 className="ui-eyebrow" id="live-hospitals">Hospitals</h3>
            <ul className="runs-hospitals" data-testid="live-hospitals">
              {liveHospitals(snapshot).map((h) => (
                <li key={h.node_id} data-node={h.node_id}>
                  <span>{h.display_name}</span>
                  <Status tone={h.tone} label={h.label} />
                </li>
              ))}
            </ul>
            <p className="runs-sent">Sent this round: {bytesText(snapshot.comm?.bytes_this_round)} of compressed updates
              between neighbours.</p>
          </section>
          <section aria-labelledby="live-agreement">
            <h3 className="ui-eyebrow" id="live-agreement">Agreement</h3>
            <p data-testid="live-agreement">{agreement.text}</p>
            {agreement.measured && c.series?.length > 0 && (
              <ResidualChart series={c.series} edges={c.edges} epsilon={c.epsilon} totalRounds={progress.total || 20} />
            )}
            {agreement.measured && (
              <p className="runs-note">The lines show how far apart neighbouring hospitals&apos; models are; the dotted
                line is the agreement line.</p>
            )}
          </section>
        </div>
        <p className="runs-privacy">
          This view shows each hospital&apos;s status only. A hospital&apos;s own scores and learning curve stay in
          its own console.
        </p>
      </Card>
    </>
  );
}

// The newest run once it is over (design screen O4): how it ended in plain words, and what to try next.
function FinishedRun({ snapshot, entry }) {
  const done = finishedRun(snapshot, entry);
  if (!done) return null;
  const tone = done.tone === "ok" ? "ok" : done.tone;
  return (
    <>
      <Banner tone={tone} title={done.title} data-testid="finished-run" data-tone={tone}>
        <p>{done.body}</p>
        {done.next && <p className="runs-next">What to try: {done.next}</p>}
      </Banner>
      {["completed", "ended_without_consensus"].includes(snapshot.run.state) && (
        <ConsensusModel runId={snapshot.run.run_id} />
      )}
    </>
  );
}

const when = (iso) => {
  if (!iso) return "-";
  const d = new Date(iso);
  return `${d.toLocaleDateString(undefined, { day: "numeric", month: "short" })}, ${String(d.getHours()).padStart(2, "0")}:`
    + `${String(d.getMinutes()).padStart(2, "0")}`;
};

// Earlier runs and how each ended (GET /api/runs).
function History({ history, snapshot }) {
  const live = snapshot?.run;
  return (
    <Card title="Run history" data-testid="run-history">
      {history.error && <p className="start-dialog__message" role="status">{history.error}</p>}
      {history.runs == null && !history.error && <Skeleton lines={3} label="Loading the run history" />}
      {history.runs?.length === 0 && (
        <p className="runs-note" data-testid="run-history-empty">No runs yet. Runs appear here once one has started.</p>
      )}
      {history.runs?.length > 0 && (
        <table className="runs-table">
          <thead><tr><th scope="col">Run</th><th scope="col">Started</th><th scope="col">Model</th><th scope="col">Result</th></tr></thead>
          <tbody>
            {history.runs.map((r) => (
              <tr key={r.run_id} data-run={r.run_id}>
                <th scope="row" data-label="Run">{r.run_id}</th>
                <td data-label="Started">{when(r.started_at)}</td>
                <td data-label="Model">{r.engine}</td>
                <td data-label="Result">
                  <span className="runs-tags">
                    {historyTags(r, live?.run_id === r.run_id ? live.state : null).map((t) => (
                      <Tag key={t.text} tone={t.tone}>{t.text}</Tag>
                    ))}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

// The Runs tab's home (/app/runs): the live run, or the next run with Start (and how the last one ended), then
// the history. Only real data: with no hub answer yet it says it is connecting, never shows made-up runs.
export default function Runs({ snapshot, connection, onStart }) {
  const ctl = useControl();
  const [stopping, setStopping] = useState(false);
  const [removing, setRemoving] = useState(null);
  const run = snapshot?.run;
  const history = useRunHistory(`${run?.run_id || ""}:${run?.state || ""}:${run?.waiting ? "w" : ""}`);
  const active = runActive(snapshot);
  const entry = history.runs?.find((r) => r.run_id === run?.run_id) || null;
  return (
    <section className="section runs" data-testid="runs-page">
      <div className="page runs__page">
        <SectionHeading title="Runs" />
        <p className="runs-subtitle">Start a training run, follow it, and see how earlier runs ended.</p>
        {!snapshot && <Card><Skeleton lines={3} label="Connecting to your hub" /></Card>}
        {snapshot && active && (
          <LiveRun snapshot={snapshot} ctl={ctl} onStop={() => setStopping(true)} onRemove={setRemoving} />
        )}
        {snapshot && !active && (
          <>
            {/* a "stalled" run waits for the history: the hospitals may have recorded how it really ended */}
            {!(run?.state === "stalled" && history.runs == null) && <FinishedRun snapshot={snapshot} entry={entry} />}
            <NextRun snapshot={snapshot} connection={connection} onStart={onStart} />
          </>
        )}
        {snapshot && <History history={history} snapshot={snapshot} />}
      </div>
      {run && <StopDialog open={stopping} runId={run.run_id} onClose={() => setStopping(false)} act={ctl.act}
        busy={ctl.busy === "stop"} />}
      <RemoveDialog member={removing} onClose={() => setRemoving(null)} />
    </section>
  );
}

