import { useState } from "react";
import favicon from "@assets/favicon.svg";
import Topology from "./components/Topology.jsx";
import StartDialog from "./components/StartDialog.jsx";
import { PillButton } from "./components/ui.jsx";
import Overview from "./pages/Overview.jsx";
import TrainingMonitor from "./pages/TrainingMonitor.jsx";
import Communication from "./pages/Communication.jsx";
import AuditLog from "./pages/AuditLog.jsx";
import Assessment from "./pages/Assessment.jsx";
import Nodes from "./pages/Nodes.jsx";
import JoinCodes from "./pages/JoinCodes.jsx";
import DemoBanner from "./components/DemoBanner.jsx";
import { Capabilities, useReadOnly } from "./capabilities.js";
import { control, useSnapshot } from "./useSnapshot.js";
import { Link } from "./router.js";
import { APP, APP_GROUPS, DEMO_ROUTES, groupOf } from "./routes.js";
import { configuredEngines, runStateLabel, startReadiness } from "./overview.js";

// The run's state and its buttons, on every page. Start opens the Start dialog (engine and hospitals first);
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
          {/* a down hospital can be overridden: the dialog says what that costs and offers "Start anyway" */}
          <PillButton variant="primary" onClick={onStart} disabled={busy || !(ready.ok || ready.forceable)} aria-busy={running}
            aria-describedby={!running && !ready.ok ? "start-reason" : undefined} data-testid="start-run">
            {running ? `Training: round ${round} of ${run.total_rounds}` : "Start a run"}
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
        </div>}
      </div>
      {message && <p className="page control-strip__message" role="status">{message}</p>}
    </div>
  );
}

// The top bar's groups of pages; a group's link opens its first page.
function Nav({ route, username, onLogout }) {
  const group = groupOf(route);
  return (
    <nav className="nav" aria-label="Dashboard sections">
      {APP_GROUPS.map((g) => (
        <Link key={g.label} to={g.routes[0].path} className={`nav__item${g === group ? " nav__item--active" : ""}`}
          aria-current={route === g.routes[0].path ? "page" : undefined}>
          {g.label}
        </Link>
      ))}
      <button type="button" className="nav__item logout" onClick={onLogout} title={`Logged in as ${username}`}>
        Log out
      </button>
    </nav>
  );
}

// The pages of the current group, under the top bar (only for a group of more than one page).
function SubNav({ group, route }) {
  return (
    <nav className="subnav" aria-label={`${group.label} pages`}>
      <div className="page subnav__inner">
        {group.routes.map((r) => (
          <Link key={r.path} to={r.path} className={`subnav__item${route === r.path ? " subnav__item--active" : ""}`}
            aria-current={route === r.path ? "page" : undefined}>
            {r.label}
          </Link>
        ))}
      </div>
    </nav>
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

// The dashboard, under /app (main.jsx renders it only for a signed-in organiser); route is the page's path.
// With demo, the pages that show the run under /demo (DEMO_ROUTES), read-only, fed by the demo hub's stream
// (server/demo-hub.js): no Overview (its next steps are the organiser's), no Start, no organiser pages.
export default function App({ route, username, onLogout, demo = false }) {
  const { snapshot, connection } = useSnapshot({ demo });
  const [starting, setStarting] = useState(false);
  const start = () => setStarting(true);
  const group = groupOf(route);
  // the dashboard page to show: a demo path stands for the /app page it replays
  const page = demo ? DEMO_ROUTES.find((r) => r.path === route)?.app : route;
  const waiting = demo && !snapshot;

  return (
    <Capabilities.Provider value={{ readOnly: demo }}>
      <header className="topbar">
        <div className="page topbar__inner">
          <Link className="brand" to={demo ? "/" : APP}>
            <img src={favicon} alt="" width="28" height="28" />
            <span>MedChain</span>
          </Link>
          {demo ? <DemoNav route={route} /> : <Nav route={route} username={username} onLogout={onLogout} />}
          <span className={`live live--${demo && connection === "live" ? "demo" : connection}`}>
            {connection === "live" ? (demo ? "Demo" : "Live") : connection}
          </span>
        </div>
      </header>
      {demo && <DemoBanner loop={snapshot?.demo} connection={connection} />}
      {!demo && group.routes.length > 1 && <SubNav group={group} route={route} />}
      {/* the demo shows nothing until its first frame: no placeholder engine or "0 of 0 hospitals" */}
      {!waiting && <ControlStrip snapshot={snapshot} connection={connection} onStart={start} />}
      {!demo && <StartDialog open={starting} snapshot={snapshot} connection={connection} onClose={() => setStarting(false)} />}
      <main hidden={waiting}>
        {!demo && page === "/app" && <Overview snapshot={snapshot} connection={connection} onStart={start} />}
        {page === "/app/topology" && <Topology snapshot={snapshot} />}
        {page === "/app/training" && <TrainingMonitor snapshot={snapshot} />}
        {page === "/app/communication" && <Communication snapshot={snapshot} />}
        {page === "/app/nodes" && <Nodes snapshot={snapshot} />}
        {page === "/app/audit" && <AuditLog snapshot={snapshot} />}
        {!demo && page === "/app/assessment" && <Assessment snapshot={snapshot} />}
        {!demo && page === "/app/join-codes" && <JoinCodes />}
      </main>
      <footer className="footer">
        <div className="page">
          {demo
            ? "A demo hub: a recorded training run on public data, played on a loop. Nothing here is live, and no hospital is contacted."
            : <>The dashboard only observes training: it reads Postgres and the WebSocket and never coordinates it.
              Risk assessments are relayed to one hospital node and not stored.</>}
        </div>
      </footer>
    </Capabilities.Provider>
  );
}
