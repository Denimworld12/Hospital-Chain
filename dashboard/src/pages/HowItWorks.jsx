import architecture from "@figures/system-architecture.svg";
import roundFlow from "@figures/qgadmm-round-flow.svg";
import PublicPage from "../components/PublicPage.jsx";
import { DisclosureCards, PrivacyLimits } from "../components/Disclosure.jsx";
import { SectionHeading } from "../components/ui.jsx";
import { isDemoHub } from "../hub.js";
import { Link } from "../router.js";
import { HOW_IT_WORKS, JOIN, SIGN_IN } from "../routes.js";

const STEPS = [
  ["Each hospital trains on its own computer.",
    "Training reads the hospital's patient rows where they are and never sends them anywhere. In this research "
    + "release those rows are a slice of the public UCI heart-disease data, which the organiser's hub hands the "
    + "hospital when it joins."],
  ["Only signed, compressed updates travel, and only to neighbours.",
    "Hospitals sit in a chain. In each round a hospital sends its neighbours a small model update over TLS, "
    + "signed with its own key. With Q-GADMM and the default model an update is about 12 bytes."],
  ["The chain agrees on one shared model.",
    "Round after round the neighbours' copies move closer, until every link agrees: one heart-disease model, "
    + "trained on every hospital's rows without pooling them."],
  ["Hospitals join with a one-time code and can leave at any time.",
    "A new hospital is added to the end of the chain at a round boundary, and a leaving one's neighbours bridge "
    + "the gap, while training keeps going."],
];

const ARCHITECTURE_ALT = "MedChain at a glance: an organiser hub (dashboard, observer and database, directory, "
  + "certificate authority) that trains nothing; hospitals in a chain train on their own data and send only signed "
  + "Q-GADMM updates to their neighbours over Tailscale; a new hospital joins with a join code";
const ROUND_ALT = "One Q-GADMM round on a chain A - B - C: the head hospitals A and C train and send B a 2-bit packet; "
  + "B rebuilds their snapshots, trains and replies; both ends of each link update the same correction with no extra "
  + "message; rounds repeat until every link agrees";

const CARDS = [
  ["Who decides membership",
    "The organiser's directory service places each hospital in the chain and signs every membership change; each "
    + "hospital checks that signature, whoever delivers it. The changes form a tamper-evident log (not a "
    + "blockchain): two different versions are noticed where copies meet, and the run pauses. The directory "
    + "never runs training, which keeps going if it goes down. In this release it also hands out the public data "
    + "slices."],
  ["What the organiser can do",
    "Start, pause and stop runs; admit and remove hospitals; read each hospital's training numbers during a run, "
    + "the agreed model once every hospital has finished at consensus, and each hospital's proof of origin; send a "
    + "node risk assessments; and, in this release, hand each hospital its data slice."],
  ["What the organiser can't do",
    "Hold a hospital's private keys: a hospital that joins with a code makes its own on its own computer. Use the "
    + "dashboard's credential for one node to reach another. Swap a hospital's key unnoticed everywhere: "
    + "neighbours check each update against the key in the signed membership log. But today one directory key, "
    + "the organiser's, signs that log alone, so it could add its own node or vouch for a key it holds, and that "
    + "is noticed only where two copies of the log meet. Co-signed entries are planned."],
];

// The public "How it works" page (/how-it-works): what MedChain does, in four steps and the two figures
// from docs/figures. Static: no session, no API call, no live data.
export default function HowItWorks() {
  return (
    <PublicPage path={HOW_IT_WORKS} testId="how-it-works">
      <section className="section">
        <div className="page guide">
          <SectionHeading as="h1" eyebrow="How it works" title="Train together, share updates not rows"
            tagline="one model, many hospitals" />
          <ol className="guide__steps">
            {STEPS.map(([title, body]) => (
              <li key={title} className="card guide__step">
                <h3 className="guide__step-title">{title}</h3>
                <p>{body}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>
      <section className="section section--white">
        <div className="page guide">
          <SectionHeading eyebrow="The pieces" title="Who runs what" />
          <figure className="guide__figure">
            <img src={architecture} width="1000" height="965" alt={ARCHITECTURE_ALT} />
            <figcaption>
              The organiser&apos;s hub watches and places hospitals in the chain; the hospitals do the training.
            </figcaption>
          </figure>
          <SectionHeading eyebrow="One round" title="What crosses the chain" />
          <figure className="guide__figure">
            <img src={roundFlow} width="1200" height="1350" alt={ROUND_ALT} />
            <figcaption>
              One Q-GADMM round on a three-hospital chain: in a round, these small packets are all that travels between neighbours.
            </figcaption>
          </figure>
        </div>
      </section>
      <section className="section">
        <div className="page guide">
          <SectionHeading eyebrow="Trust" title="What it does and doesn't share" />
          <DisclosureCards leavesTitle="What leaves a hospital's computer" staysTitle="What stays on it" />
          <PrivacyLimits />
          <div className="guide__cards">
            {CARDS.map(([title, body]) => (
              <article key={title} className="card guide__card">
                <h3 className="guide__step-title">{title}</h3>
                <p>{body}</p>
              </article>
            ))}
          </div>
          <div className="hero__actions guide__actions">
            <Link className="pill pill--primary" to={JOIN}>Join as a hospital</Link>
            {!isDemoHub() && <Link className="pill pill--secondary" to={SIGN_IN}>Sign in</Link>}
          </div>
        </div>
      </section>
    </PublicPage>
  );
}
