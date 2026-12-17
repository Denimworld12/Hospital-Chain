import { SectionHeading } from "../components/ui.jsx";
import { checkInStatus, snapshotTime } from "../memberStatus.js";

// Signed check-ins (Security tab, /app/security/check-ins; also the demo's /demo/nodes): proof of origin, what each
// hospital's own machine says about itself, in messages signed with the key that signs its training updates and
// checked by the observer against the key the directory has on record (node/proof.py). Nothing here comes from the
// dashboard or from a button press. Removing a member is on the Network tab; a hospital's host facts (computer
// name, operating system, uptime) are its own business and are not shown to the organiser.

// the pill colour per check-in status; the words come from checkInStatus ("None since 09:12")
const BADGE = { verified: "status-pill--sage", rejected: "status-pill--orange", stale: "status-pill--grey",
  none: "status-pill--grey" };

function duration(s) {
  if (s == null) return "-";
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m ${Math.floor(s % 60)}s`;
}

function ago(s) {
  return s == null ? "-" : s < 60 ? `${Math.round(s)} s ago` : `${duration(s)} ago`;
}

function Rtts({ rtts, names }) {
  const entries = Object.entries(rtts || {});
  if (!entries.length) return "no neighbours yet";
  return entries.map(([id, ms]) => (
    <div key={id} title={id}>
      {names[id] || id}: {ms == null ? <span className="bad">no answer</span> : `${ms} ms`}
    </div>
  ));
}

export default function CheckIns({ snapshot }) {
  const now = snapshotTime(snapshot);
  const chain = snapshot?.topology?.chain || [];
  const names = Object.fromEntries((snapshot?.nodes || []).map((n) => [n.node_id, n.display_name]));
  // every hospital the dashboard knows, with its newest proof (or none: a node that never sent one is listed too)
  const byId = Object.fromEntries((snapshot?.proofs || []).map((p) => [p.node_id, p]));
  // outside the chain, only a hospital still proving itself is listed (a removed one goes quiet and drops off)
  const outside = Object.keys(byId).filter((id) => !chain.includes(id) && byId[id].status === "verified");
  const proofs = [...new Set([...chain, ...outside])].map((id) => byId[id] || {
    node_id: id, display_name: names[id] || id, status: "none", message: null, seconds_since_proof: null,
  });
  return (
    <section className="section">
      <div className="page">
        <SectionHeading
          eyebrow="Signed by each hospital's own key, checked by the hub"
          title="Signed check-ins"
          tagline="proof that each hospital is a real machine"
        />
        <p>
          Every node sends the observer a status message every 10 seconds, signed with the Ed25519 key that signs its
          training updates. The observer checks the signature against the key the directory has on record for that
          hospital and refuses (and audits) anything else. Round-trip times are measured live.
        </p>
        <div className="journal-wrap">
          <table className="journal" data-testid="proofs">
            <thead>
              <tr>
                <th>Hospital</th>
                <th>Signed check-ins</th>
                <th>Round trip to neighbours</th>
                <th className="num">Data rows</th>
                <th>Last signed message</th>
                <th>Chain</th>
              </tr>
            </thead>
            <tbody>
              {proofs.map((p) => {
                const m = p.message || {};
                const badge = { cls: BADGE[p.status] || BADGE.none, text: checkInStatus(p, now).label };
                return (
                  <tr key={p.node_id} data-node={p.node_id} data-proof={p.status}>
                    <td title={p.node_id}>
                      <strong>{names[p.node_id] || p.display_name}</strong>
                      <div className="checksum">{p.node_id}</div>
                    </td>
                    <td>
                      <span className={`status-pill ${badge.cls}`}>{badge.text}</span>
                      {p.key_fingerprint && <div className="checksum">key {p.key_fingerprint}</div>}
                      {p.rejection && <div className="bad">{p.rejection}</div>}
                    </td>
                    <td>
                      <Rtts rtts={m.neighbours_rtt_ms} names={names} />
                    </td>
                    <td className="num">{m.data_rows ?? "-"}</td>
                    <td>
                      {ago(p.seconds_since_proof)}
                      {Math.abs(m.clock_skew_s || 0) > 60 && (
                        <div className="bad" title="the hospital's clock differs from the hub's; proofs still count">
                          clock {m.clock_skew_s > 0 ? "behind" : "ahead"} by {duration(Math.abs(m.clock_skew_s))}
                        </div>
                      )}
                    </td>
                    <td>{chain.includes(p.node_id) ? "in the training order" : "not in the training order"}</td>
                  </tr>
                );
              })}
              {proofs.length === 0 && (
                <tr>
                  <td colSpan={6} className="journal__empty">
                    No signed status message yet. A node sends its first one about 10 seconds after it starts.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
