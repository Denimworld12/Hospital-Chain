import { useCallback, useEffect, useState } from "react";
import { SectionHeading } from "../components/ui.jsx";
import { Banner, Button, Card, EmptyState, Skeleton, Status, Tag } from "../ui/index.js";
import { notAuthorized } from "../auth.js";
import { Link } from "../router.js";
import { activityLog, safetyPause, whenText } from "../activity.js";
import { checkInFacts, checkIns, checkInStatus, snapshotTime } from "../memberStatus.js";

// The Security tab (/app/security): what happened in the network and who did it (the activity log, in sentences),
// what this hub can and can never see, and each hospital's signed check-ins. Nothing here can be edited.
// The log comes from GET /api/activity (server/activity.js), read when the tab opens and every 15 s while it is open;
// the check-ins come with the live snapshot.

const REFRESH_MS = 15000;

// The activity log's entries: { status: "loading" | "ready" | "error", entries, checkedAt }.
export function useActivity() {
  const [state, setState] = useState({ status: "loading", entries: [], checkedAt: null });
  const load = useCallback(async () => {
    try {
      const res = await fetch("/api/activity");
      if (notAuthorized(res)) return;
      if (!res.ok) throw new Error(String(res.status));
      const data = await res.json();
      setState({ status: "ready", entries: data.entries || [], checkedAt: Date.now() });
    } catch {
      setState((s) => ({ ...s, status: s.entries.length ? "ready" : "error", stale: true }));
    }
  }, []);
  useEffect(() => {
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);
  return { ...state, reload: load };
}

// The shield drawn in the empty log.
const SHIELD = (
  <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    <path d="M12 3 4.5 6v6c0 4.5 3.2 7.8 7.5 9 4.3-1.2 7.5-4.5 7.5-9V6z" /><path d="m9 12 2 2 4-4" />
  </svg>
);

function ActivityLog({ activity, rows, onRetry }) {
  if (activity.status === "loading") return <Skeleton lines={5} label="Loading the activity log" />;
  if (activity.status === "error") {
    return (
      <Banner tone="attention" title="Couldn't load the activity log."
        actions={<Button variant="quiet" size="sm" onClick={onRetry}>Try again</Button>}>
        <p>The hub didn&apos;t answer. Nothing was lost: the log is kept on the hub, and this page tries again by itself.</p>
      </Banner>
    );
  }
  if (!rows.length) {
    return (
      <EmptyState icon={SHIELD} title="Nothing recorded yet" titleAs="h3" data-testid="activity-empty"
        action={<Link className="ui-btn ui-btn--quiet" to="/app/network">Go to Network</Link>}>
        <p>Joins, removals, runs and security checks are recorded here as they happen.</p>
      </EmptyState>
    );
  }
  return (
    <ol className="activity" data-testid="activity-log">
      {rows.map((r) => (
        <li key={r.id} className={`activity__row${r.tag ? ` activity__row--${r.tag}` : ""}`} data-tag={r.tag || undefined}>
          <time className="activity__when" dateTime={r.ts}>{r.when}</time>
          <div className="activity__what">
            <p className="activity__text">
              {r.text}
              {r.tag === "check" && <> <Tag tone="attention">Check</Tag></>}
              {r.tag === "alarm" && <> <Tag tone="attention">Safety pause</Tag></>}
            </p>
            {(r.detail || r.repeat) && (
              <p className="activity__detail">{[r.repeat, r.detail].filter(Boolean).join(" · ")}</p>
            )}
          </div>
          <span className="activity__who">{r.who}</span>
        </li>
      ))}
    </ol>
  );
}

// What this hub holds and what it never does: true of today's hub (the dashboard reads Postgres; training updates go
// hospital to hospital; a hospital's model reaches the hub only once the run agreed and the model is released).
function HubSees() {
  return (
    <Card title="What this hub can see" data-testid="hub-sees">
      <ul className="security__list">
        <li>Which hospitals are members, whether they are online, and the name and system of the computer each one runs on.</li>
        <li>How many usable patient rows each hospital has: a count, never the rows.</li>
        <li>Run progress: the round, how far apart the hospitals&apos; models are, and how many bytes they sent each other.</li>
        <li>Each hospital&apos;s training scores per round, measured on its own held-out patients.</li>
        <li>The agreed model, once the hospitals agree and it is released.</li>
      </ul>
      <h3 className="security__subhead">What it can never see</h3>
      <ul className="security__list">
        <li>Any patient record or value. Patient data stays on each hospital&apos;s own computer.</li>
        <li>Any hospital&apos;s own model during a run.</li>
        <li>The updates hospitals send each other: they go hospital to hospital, and the hub only logs their size and checksum.</li>
      </ul>
    </Card>
  );
}

function CheckIns({ snapshot }) {
  const rows = checkIns(snapshot);
  const now = snapshotTime(snapshot);
  const chain = snapshot?.topology?.chain || [];
  return (
    <Card title="Signed check-ins" data-testid="check-ins"
      lead="Each hospital signs a short status message every 10 seconds with its own key. The hub checks it against the key on record.">
      {!snapshot ? <Skeleton lines={3} label="Loading check-ins" />
        : rows.length === 0 ? <p className="security__none">No hospital has joined yet, so there are no check-ins.</p>
          : (
            <ul className="check-ins">
              {rows.map((p) => {
                const st = checkInStatus(p, now);
                const facts = checkInFacts(p, chain);
                return (
                  <li key={p.node_id} className="check-ins__row" data-node={p.node_id} data-proof={p.status}>
                    <span className="check-ins__name">
                      {p.display_name}
                      <span className="check-ins__id">{p.node_id}</span>
                    </span>
                    <Status tone={st.tone} label={st.label} />
                    {p.rejection && <span className="check-ins__why" data-testid="check-in-rejection">{p.rejection}</span>}
                    <span className="check-ins__facts">
                      {facts.map((f) => <span key={f.key} data-fact={f.key}>{f.text}</span>)}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
    </Card>
  );
}

// The page, from its data: the snapshot (for names, the run and the check-ins) and the activity log's state.
export function SecurityView({ snapshot, activity, onRetry = () => {}, now = Date.now() }) {
  const names = {
    ...Object.fromEntries((snapshot?.proofs || []).map((p) => [p.node_id, p.display_name])),
    ...Object.fromEntries((snapshot?.nodes || []).map((n) => [n.node_id, n.display_name])),
  };
  const rows = activityLog(activity.entries, names, now);
  const alarm = safetyPause(activity.entries, snapshot?.run);
  return (
    <section className="section" data-testid="security-page">
      <div className="page security">
        <div className="console-page-head">
          <div>
            <SectionHeading as="h1" title="Security" />
            <p className="console-page-head__lead">What happened in your network, and who did it. Nothing here can be edited.</p>
          </div>
          <Button variant="quiet" href="/api/activity/log.csv" download data-testid="download-log">Download log</Button>
        </div>
        {alarm && (
          <Banner tone="alarm" title={`Training paused for safety at ${whenText(alarm.ts, now).replace(/^Today /, "")}.`}
            data-testid="safety-pause">
            <p>
              Hospitals received different versions of the member list. This can mean the hub was changed without your
              knowledge. The run stays paused until every hospital reports the same list.
            </p>
          </Banner>
        )}
        <div className="security__grid">
          <Card title="Activity log" className="security__log">
            <ActivityLog activity={activity} rows={rows} onRetry={onRetry} />
          </Card>
          <div className="security__side">
            <HubSees />
            <CheckIns snapshot={snapshot} />
          </div>
        </div>
      </div>
    </section>
  );
}

export default function Security({ snapshot }) {
  const activity = useActivity();
  return <SecurityView snapshot={snapshot} activity={activity} onRetry={activity.reload} />;
}
