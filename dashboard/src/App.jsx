import { useState } from "react";
import favicon from "@assets/favicon.svg";
import Topology from "./components/Topology.jsx";
import StartDialog from "./components/StartDialog.jsx";
import { PillButton } from "./components/ui.jsx";
import Network from "./pages/Network.jsx";
import TrainingMonitor from "./pages/TrainingMonitor.jsx";
import Communication from "./pages/Communication.jsx";
import AuditLog from "./pages/AuditLog.jsx";
import Assessment from "./pages/Assessment.jsx";
import CheckIns from "./pages/CheckIns.jsx";
import JoinCodes from "./pages/JoinCodes.jsx";
import Models from "./pages/Models.jsx";
import Settings from "./pages/Settings.jsx";
import Runs from "./pages/Runs.jsx";
import DemoBanner from "./components/DemoBanner.jsx";
import { BottomBar, ConsoleHeader, TabPages } from "./components/ConsoleShell.jsx";
import { NotFound } from "./components/NotFound.jsx";
import { Capabilities, useReadOnly } from "./capabilities.js";
import { control, useSnapshot } from "./useSnapshot.js";
import { Link } from "./router.js";
import { APP_HOME, DEMO_ROUTES, pageOf } from "./routes.js";
import { configuredEngines, runStateLabel, startReadiness } from "./overview.js";

// The run's state in one line, on every demo page (read-only: the demo has no buttons). The organiser's Start,
// Pause and Stop live on the Runs tab (pages/Runs.jsx). Start opens the Start dialog (engine and hospitals first);
// with nothing it could start, it is disabled and says why instead of failing after the click.
function ControlStrip({ snapshot, connection, onStart }) {
  const readOnly = useReadOnly();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const run = snapshot?.run;
  const state = run?.state || "idle";
  const running = state === "running" || state === "paused";
  const ready = startReadiness(snapshot, connection);
  const engines = configuredEngines(snapshot);
  const round = Math.max(0, ...(snapshot?.nodes || []).filter((n) => n.status === "alive").map((n) => n.current_round || 0));

  const act = async (action) => {
    setBusy(true);
    setMessage("");
    try {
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
          <span className="control-strip__run" data-testid="run-state">
            {run ? `${run.run_id} / ${runStateLabel(state)} / ${run.engine || snapshot?.engine}` : "No training run yet"}
            {!running && !readOnly && engines.length > 0 && <span data-testid="configured-engine"> / next run: {engines.join(", ")}</span>}
            {run?.missing?.length > 0 && (
              <span className="bad" data-testid="run-missing">
                {" "}- incomplete: {run.missing.map((n) => n.display_name).join(", ")} never took part
              </span>
            )}
          </span>
        </div>
        {!readOnly && <div className="control-strip__actions">
          {!running && !ready.ok && (
            <span className="control-strip__reason" id="start-reason" data-testid="start-reason">{ready.reason}</span>
          )}
          <PillButton variant="primary" onClick={onStart} disabled={busy || !ready.ok} aria-busy={running}
            aria-describedby={!running && !ready.ok ? "start-reason" : undefined} data-testid="start-run">
            {running ? `Training: round ${round} of ${run.total_rounds}` : "Start a run"}
          </PillButton>
          {/* a hospital that is not online can be overridden, as a separate choice: the dialog says what that costs */}
          {!running && ready.forceable && (
            <PillButton variant="secondary" onClick={onStart} disabled={busy} data-testid="start-run-force">
              Start anyway...
            </PillButton>
          )}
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
        </div>}
      </div>
      {message && <p className="page control-strip__message" role="status">{message}</p>}
    </div>
  );
}

// The read-only demo's top bar: its pages in one row (no organiser groups, no log out).
function DemoNav({ route }) {
  return (
    <nav className="nav" aria-label="Demo pages">
      {DEMO_ROUTES.map((r) => (
        <Link key={r.path} to={r.path} className={`nav__item${route === r.path ? " nav__item--active" : ""}`}
          aria-current={route === r.path ? "page" : undefined}>
          {r.label}
        </Link>
      ))}
    </nav>
  );
}

// The organiser console, under /app (main.jsx renders it only for a signed-in organiser); route is the page's path.
// Its frame is the five tabs (components/ConsoleShell.jsx); a path that is no console page shows the not-found page.
// Start, Pause and Stop live on the Runs tab (pages/Runs.jsx); every page's header carries the run chip.
// With demo, the pages that show the run under /demo (DEMO_ROUTES), read-only, fed by the demo hub's stream
// (server/demo-hub.js): the animated topology is its home; no Network tab (its next steps and Remove are the
// organiser's), no Start, no organiser pages.
export default function App({ route, username, onLogout, demo = false }) {
  const { snapshot, connection } = useSnapshot({ demo });
  const [starting, setStarting] = useState(false);
  const start = () => setStarting(true);
  // the page to show, by key: a demo path stands for the console page it replays
  const page = demo ? DEMO_ROUTES.find((r) => r.path === route)?.page : pageOf(route);
  const waiting = demo && !snapshot;
  // /demo on a hub that runs a real network: no demo here, so no demo pages and no recorded-run wording
  const realHub = demo && connection === "unavailable";

  return (
    <Capabilities.Provider value={{ readOnly: demo }}>
      {demo ? (
        <header className="topbar">
          <div className="page topbar__inner">
            <Link className="brand" to="/">
              <img src={favicon} alt="" width="28" height="28" />
              <span>MedChain</span>
            </Link>
            {!realHub && <DemoNav route={route} />}
            {!realHub && (
              <span className={`live live--${connection === "live" ? "demo" : connection}`}>
                {connection === "live" ? "Demo" : connection}
              </span>
            )}
          </div>
        </header>
      ) : (
        <ConsoleHeader route={route} snapshot={snapshot} connection={connection} username={username} onLogout={onLogout} />
      )}
      {demo && <DemoBanner loop={snapshot?.demo} connection={connection} />}
      {!demo && <TabPages route={route} />}
      {/* the demo shows nothing until its first frame: no placeholder engine or "0 of 0 hospitals" */}
      {demo && !waiting && <ControlStrip snapshot={snapshot} connection={connection} onStart={start} />}
      {!demo && <StartDialog open={starting} snapshot={snapshot} connection={connection} onClose={() => setStarting(false)} />}
      <main hidden={waiting} className={demo ? undefined : "console-main"}>
        {!demo && !page && <NotFound path={route} to={APP_HOME} label="Go to Network" />}
        {!demo && page === "network" && (
          <Network snapshot={snapshot} connection={connection} username={username} onStart={start} />
        )}
        {demo && page === "topology" && <Topology snapshot={snapshot} />}
        {!demo && page === "runs" && <Runs snapshot={snapshot} connection={connection} onStart={start} />}
        {demo && page === "training" && <TrainingMonitor snapshot={snapshot} />}
        {demo && page === "communication" && <Communication snapshot={snapshot} />}
        {page === "check-ins" && <CheckIns snapshot={snapshot} />}
        {page === "audit" && <AuditLog snapshot={snapshot} />}
        {!demo && page === "assessment" && <Assessment snapshot={snapshot} />}
        {!demo && page === "join-codes" && <JoinCodes />}
        {!demo && page === "models" && <Models />}
        {!demo && page === "settings" && <Settings username={username} onLogout={onLogout} />}
      </main>
      <footer className={`footer${demo ? "" : " console-footer"}`}>
        <div className="page">
          {realHub
            ? "This hub runs a real network: its organiser signs in to watch it."
            : demo
            ? "A demo hub: a recorded training run on public data, played on a loop. Nothing here is live, and no hospital is contacted."
            : <>The dashboard only observes training: it reads Postgres and the WebSocket and never coordinates it.
              Risk assessments are relayed to one hospital node and not stored.</>}
        </div>
      </footer>
      {!demo && <BottomBar route={route} />}
    </Capabilities.Provider>
  );
}
