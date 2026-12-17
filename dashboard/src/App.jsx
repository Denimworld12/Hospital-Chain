import { useState } from "react";
import favicon from "@assets/favicon.svg";
import Topology from "./components/Topology.jsx";
import { EngineChip, PillButton } from "./components/ui.jsx";
import TrainingMonitor from "./pages/TrainingMonitor.jsx";
import Communication from "./pages/Communication.jsx";
import AuditLog from "./pages/AuditLog.jsx";
import Assessment from "./pages/Assessment.jsx";
import Nodes from "./pages/Nodes.jsx";
import JoinCodes from "./pages/JoinCodes.jsx";
import { control, useSnapshot } from "./useSnapshot.js";
import { Link } from "./router.js";
import { APP_ROUTES } from "./routes.js";

function ControlStrip({ snapshot }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const run = snapshot?.run;
  const state = run?.state || "idle";
  const running = state === "running" || state === "paused";
  const round = Math.max(0, ...(snapshot?.nodes || []).filter((n) => n.status === "alive").map((n) => n.current_round || 0));

  const act = async (action) => {
    setBusy(true);
    setMessage("");
    try {
      // no round count: each node runs its configured training.rounds (config/*.yaml)
      const res = await control(action);
      if (!res.ok) setMessage(res.detail || res.error || "The nodes refused the request.");
    } catch {
      setMessage("Could not reach the dashboard server.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="control-strip">
      <div className="page control-strip__inner">
        <div className="control-strip__status">
          <EngineChip label={snapshot?.engine || "naive gossip baseline"} />
          <span className="control-strip__run" data-testid="run-state">
            {run ? `${run.run_id} / ${state}` : "No training run yet"}
            {run?.missing?.length > 0 && (
              <span className="bad" data-testid="run-missing">
                {" "}- incomplete: {run.missing.map((n) => n.display_name).join(", ")} never took part
              </span>
            )}
          </span>
        </div>
        <div className="control-strip__actions">
          <PillButton variant="primary" onClick={() => act("start")} disabled={busy || running} aria-busy={running}>
            {running ? `Training: round ${round} of ${run.total_rounds}` : "Start training round"}
          </PillButton>
          {state === "paused" ? (
            <PillButton variant="secondary" onClick={() => act("resume")} disabled={busy}>
              Resume
            </PillButton>
          ) : (
            <PillButton variant="secondary" onClick={() => act("pause")} disabled={busy || state !== "running"}>
              Pause
            </PillButton>
          )}
          {running && (
            // ends the run on every alive hospital (sent to each, not passed along): the way out of a run that cannot finish (a neighbour is gone)
            <PillButton variant="secondary" onClick={() => window.confirm("Stop this training run on every hospital?")
              && act("stop")} disabled={busy}>
              Stop
            </PillButton>
          )}
        </div>
      </div>
      {message && <p className="page control-strip__message" role="status">{message}</p>}
    </div>
  );
}

// The dashboard, under /app (main.jsx renders it only for a signed-in organiser); route is the page's path.
export default function App({ route, username, onLogout }) {
  const { snapshot, connection } = useSnapshot();

  return (
    <>
      <header className="topbar">
        <div className="page topbar__inner">
          <Link className="brand" to="/app">
            <img src={favicon} alt="" width="28" height="28" />
            <span>MedChain</span>
          </Link>
          <nav className="nav" aria-label="Dashboard pages">
            {APP_ROUTES.map((r) => (
              <Link key={r.path} to={r.path} className={`nav__item${route === r.path ? " nav__item--active" : ""}`}
                aria-current={route === r.path ? "page" : undefined}>
                {r.label}
              </Link>
            ))}
            <button type="button" className="nav__item logout" onClick={onLogout} title={`Logged in as ${username}`}>
              Log out
            </button>
          </nav>
          <span className={`live live--${connection}`}>{connection === "live" ? "Live" : connection}</span>
        </div>
      </header>
      <ControlStrip snapshot={snapshot} />
      <main>
        {route === "/app" && <Topology snapshot={snapshot} />}
        {route === "/app/training" && <TrainingMonitor snapshot={snapshot} />}
        {route === "/app/communication" && <Communication snapshot={snapshot} />}
        {route === "/app/nodes" && <Nodes snapshot={snapshot} />}
        {route === "/app/audit" && <AuditLog snapshot={snapshot} />}
        {route === "/app/assessment" && <Assessment snapshot={snapshot} />}
        {route === "/app/join-codes" && <JoinCodes />}
      </main>
      <footer className="footer">
        <div className="page">
          The dashboard only observes training: it reads Postgres and the WebSocket and never coordinates it.
          Risk assessments are relayed to one hospital node and not stored.
        </div>
      </footer>
    </>
  );
}
