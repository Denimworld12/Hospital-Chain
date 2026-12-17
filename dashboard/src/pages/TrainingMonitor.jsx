import microscope from "@assets/microscope.svg";
import { MetricChart } from "../components/Charts.jsx";
import ConsensusPanel, { NetworkLoss } from "../components/Consensus.jsx";
import ConsensusModel from "../components/ConsensusModel.jsx";
import { Link } from "../router.js";
import { Eyebrow, Illustration, SectionHeading } from "../components/ui.jsx";
import MemberStatus from "../components/MemberStatus.jsx";
import { snapshotTime } from "../memberStatus.js";
import { useReadOnly } from "../capabilities.js";
import { plainEngine } from "../demoCopy.js";

const pct = (v) => `${Math.round(v * 100)}%`;
const loss = (v) => (v == null ? "-" : Number(v).toFixed(2));

export default function TrainingMonitor({ snapshot }) {
  const readOnly = useReadOnly();
  // chain members in chain order, then hospitals that left (their history from this run stays visible)
  const chain = snapshot?.topology?.chain || [];
  const rank = (n) => (chain.includes(n.node_id) ? chain.indexOf(n.node_id) : chain.length);
  const nodes = [...(snapshot?.nodes || [])].sort((a, b) => rank(a) - rank(b));
  // the run's round limit; before any run there is none to show (runs default to 400 rounds, never 20)
  const total = snapshot?.run?.total_rounds || null;
  const now = snapshotTime(snapshot);
  return (
    <section className="section">
      <div className="page">
        <SectionHeading
          eyebrow={`Engine: ${readOnly ? plainEngine(snapshot?.engine) : snapshot?.engine || "naive gossip baseline"}`}
          title="Training monitor"
          tagline="each hospital learns on its own patients"
        />
        <ConsensusModel runId={snapshot?.run?.run_id} recorded={snapshot?.model} />
        <ConsensusPanel snapshot={snapshot} />
        <NetworkLoss snapshot={snapshot} />
        <div className="card-grid">
          {nodes.map((n) => {
            const series = snapshot?.metrics?.[n.node_id] || [];
            const last = series[series.length - 1];
            return (
              <article key={n.node_id} className="node-card-wrap" data-node={n.node_id}>
                <Eyebrow>
                  {n.display_name} - {n.patients} patients{chain.length > 0 && !chain.includes(n.node_id) ? " - left the chain" : ""}
                </Eyebrow>
                <div className="card node-card">
                  <div className="node-card__head">
                    <MemberStatus node={n} now={now} />
                    <span className="node-card__round">
                      {total ? `Round ${last?.round ?? 0} / ${total}` : "No run yet"}
                    </span>
                  </div>
                  <dl className="node-card__stats">
                    <div>
                      <dt>Validation loss</dt>
                      <dd>{loss(last?.loss)}</dd>
                    </div>
                    <div>
                      <dt>Accuracy</dt>
                      <dd>{last ? pct(last.accuracy) : "-"}</dd>
                    </div>
                  </dl>
                  <MetricChart data={series} dataKey="loss" title="Loss (local held-out split)" totalRounds={total || "auto"} domain={["auto", "auto"]} format={loss} />
                  <MetricChart data={series} dataKey="accuracy" title="Accuracy (local held-out split)" totalRounds={total || "auto"} domain={[0.4, 1]} format={pct} />
                </div>
              </article>
            );
          })}
        </div>
        {nodes.length === 0 && (
          <p className="empty">
            Waiting for hospital nodes to register... <Link to="/app/network/join-codes">Invite a hospital</Link> with a join code.
          </p>
        )}
      </div>
      <Illustration src={microscope} rotate={-7} className="training__accent" />
    </section>
  );
}
