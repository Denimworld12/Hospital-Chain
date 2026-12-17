import { MetricChart } from "../components/Charts.jsx";
import { Eyebrow, PillButton, SectionHeading } from "../components/ui.jsx";
import MemberStatus from "../components/MemberStatus.jsx";
import { Link } from "../router.js";
import { attention, chainHospitals, keyNumbers, nextAction } from "../overview.js";
import { snapshotTime } from "../memberStatus.js";

const loss = (v) => (v == null ? "-" : Number(v).toFixed(2));

// The dashboard's home (/app): the run's state and the one thing to do next, the four numbers that matter,
// the chain at a glance, and what needs attention. Every page it summarises is a click away.
export default function Overview({ snapshot, connection, onStart }) {
  const next = nextAction(snapshot, connection);
  const chain = chainHospitals(snapshot);
  const issues = attention(snapshot);
  const now = snapshotTime(snapshot);
  const series = snapshot?.network_loss || [];
  const total = snapshot?.run?.total_rounds || 20;

  return (
    <section className="section overview">
      <div className="page">
        <SectionHeading eyebrow="Overview" title="Your network" tagline="what is happening, and what to do next" />

        <div className={`card next-action next-action--${next.kind}`} data-testid="next-action" data-kind={next.kind}>
          <Eyebrow>Next</Eyebrow>
          <h3 className="next-action__title">{next.title}</h3>
          <p className="next-action__body">{next.body}</p>
          <div className="next-action__actions">
            {next.start && (
              <PillButton variant="primary" onClick={onStart} disabled={next.disabled}
                aria-describedby={next.disabled ? "next-action-reason" : undefined}>
                Start a run
              </PillButton>
            )}
            {next.to && <Link className="pill pill--primary" to={next.to}>{next.cta}</Link>}
            {/* a hospital that is not online can be started past: the dialog asks again and the start is recorded */}
            {next.forceable && (
              <PillButton variant="secondary" onClick={onStart} data-testid="next-action-force">Start anyway...</PillButton>
            )}
            {next.disabled && next.reason && <span className="note next-action__reason" id="next-action-reason">{next.reason}</span>}
          </div>
        </div>

        <dl className="key-numbers" data-testid="key-numbers">
          {keyNumbers(snapshot).map((k) => (
            <div key={k.key} className="card key-number" data-key={k.key}>
              <dt className="eyebrow">{k.label}</dt>
              <dd className="display-number">{k.value}</dd>
            </div>
          ))}
        </dl>

        <div className="overview__grid">
          <div className="card overview__chain">
            <Eyebrow>The chain</Eyebrow>
            {chain.length ? (
              <ol className="chain-list" data-testid="overview-chain">
                {chain.map((n) => (
                  <li key={n.node_id} data-node={n.node_id}>
                    {n.display_name || n.node_id} <MemberStatus node={n} now={now} />
                    {n.status === "alive" && n.current_round ? <span className="note"> round {n.current_round}</span> : null}
                  </li>
                ))}
              </ol>
            ) : (
              <p className="note">No hospital has joined yet.</p>
            )}
            <Link className="overview__more" to="/app/topology">Open the topology</Link>
          </div>

          <div className="card overview__loss">
            {series.length ? (
              <MetricChart data={series} dataKey="loss" title="Network training loss" totalRounds={total} domain={["auto", "auto"]}
                format={loss} />
            ) : (
              <>
                <Eyebrow>Network training loss</Eyebrow>
                <p className="note">Appears once a run has finished its first round.</p>
              </>
            )}
            <Link className="overview__more" to="/app/training">Open training</Link>
          </div>

          <div className="card overview__attention" data-testid="attention">
            <Eyebrow>Needs attention</Eyebrow>
            {issues.length ? (
              <ul className="attention-list">
                {issues.map((i) => (
                  <li key={i.key}><Link to={i.to}>{i.text}</Link></li>
                ))}
              </ul>
            ) : (
              <p className="note">Nothing right now.</p>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
