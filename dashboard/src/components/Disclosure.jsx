// What a hospital's computer sends out, what it keeps, and the limits of "rows are not shared": one list for
// both public guide pages (/how-it-works, /join), so they cannot drift apart. It matches what the code does today:
// node/proof.py (the signed proof of origin), node/main.py GET /model (status numbers and held-out score for the
// dashboard; weights only after a run has finished at consensus), directory/enroll.py (the hub hands out the public data slices) and the README's "Honest accounting".

export const LEAVES = [
  "Signed model updates, to your neighbours in the chain only.",
  "Heartbeats, training numbers (loss, accuracy, bytes sent) and audit events, for the organiser's dashboard.",
  "A signed proof of where your node runs: hostname, OS, uptime, Tailscale name, round-trip times to your "
    + "neighbours, and how many data rows you hold (the count, not the rows).",
  "During a run, your model's round, residual and its score on your held-out patients: numbers, never its weights.",
  "Your trained model's weights only after every hospital on the run has finished at consensus, when the "
    + "organiser's dashboard asks one hospital for the agreed model.",
  "The answer to each risk assessment the organiser's dashboard sends your node (it stores none).",
];

export const STAYS = [
  "Your data: training reads it on your computer only and never sends it anywhere.",
  "Your private keys, made on your computer when you join with a code.",
  "The files in the installer's MedChain folder. Don't share that folder.",
];

// The README's privacy-limits paragraph ("What 'patient data stays home' does not protect against"), for a
// public reader.
export function PrivacyLimits() {
  return (
    <div className="guide__callout guide__limits" data-testid="privacy-limits">
      <p>
        <b>What this does not protect against.</b> Training never sends a patient row anywhere, but the model
        updates and weights that do leave are computed from those rows, and can leak information about the patients
        behind them.
        MedChain adds no differential privacy and no secure aggregation: each neighbour sees your quantized update
        in the clear (under TLS, so only that neighbour), and the dashboard shows each hospital&apos;s loss and
        accuracy. A hospital whose every neighbour forges training numbers can be made to stop early; if every
        hospital on a run is, the model the dashboard then fetches is still in training. Without TLS, anyone with
        the network&apos;s shared secret can read a node&apos;s model at any time. Treat the claim as &quot;rows are
        not shared&quot;, not as a formal privacy guarantee.
      </p>
      <p>
        <b>Research release.</b> Each hospital&apos;s rows are a slice of the public UCI heart-disease data, which
        the organiser&apos;s hub hands out when the hospital joins. What MedChain shows is that training never moves
        rows; a real deployment would train on each hospital&apos;s own records.
      </p>
    </div>
  );
}

export function DisclosureCards({ leavesTitle = "Leaves your computer", staysTitle = "Stays on it" }) {
  return (
    <div className="guide__cards">
      <article className="card guide__card" data-testid="leaves">
        <h3 className="guide__step-title">{leavesTitle}</h3>
        <ul>{LEAVES.map((l) => <li key={l}>{l}</li>)}</ul>
      </article>
      <article className="card guide__card" data-testid="stays">
        <h3 className="guide__step-title">{staysTitle}</h3>
        <ul>{STAYS.map((l) => <li key={l}>{l}</li>)}</ul>
      </article>
    </div>
  );
}
