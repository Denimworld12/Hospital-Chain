import architecture from "@figures/system-architecture.svg";
import roundFlow from "@figures/qgadmm-round-flow.svg";
import PublicPage from "../components/PublicPage.jsx";
import { SectionHeading } from "../components/ui.jsx";
import { Link } from "../router.js";
import { HOW_IT_WORKS, JOIN, SIGN_IN } from "../routes.js";

const STEPS = [
  ["Each hospital trains on its own patients.", "The model learns on the hospital's own computer. Patient rows never leave it."],
  ["Only signed, compressed updates travel, and only to neighbours.",
    "Hospitals sit in a chain. Each one sends its two neighbours a small model update over TLS, signed with a key "
    + "only that hospital holds. With Q-GADMM an update is a 2-bit packet of a few bytes."],
  ["The chain agrees on one shared model.",
    "Round after round the neighbours' copies move closer, until every link agrees: one heart-disease model, "
    + "trained on every hospital's patients without pooling them."],
  ["Hospitals join with a one-time code and can leave at any time.",
    "A new hospital is added to the end of the chain at a round boundary, and a leaving one's neighbours bridge "
    + "the gap, while training keeps going."],
];

const ARCHITECTURE_ALT = "MedChain at a glance: an organiser hub (dashboard, observer and database, directory, "
  + "certificate authority) holds no patient data; hospitals in a chain train on their own data and send only signed "
  + "Q-GADMM updates to their neighbours over Tailscale; a new hospital joins with a join code";
const ROUND_ALT = "One Q-GADMM round on a chain A - B - C: the head hospitals A and C train and send B a 2-bit packet; "
  + "B rebuilds their snapshots, trains and replies; both ends of each link update the same correction with no extra "
  + "message; rounds repeat until every link agrees";

const CARDS = [
  ["What leaves a hospital",
    "Signed model updates, to its two chain neighbours only. Heartbeats and training numbers (loss, bytes sent) "
    + "for the organiser's dashboard, and a signed proof of where the node runs (hostname, OS, uptime). "
    + "Never patient rows, and never the hospital's private keys."],
  ["Who decides membership",
    "A small directory service on the organiser's hub places each hospital in the chain and signs every "
    + "membership change; each hospital checks that signature, whoever delivers it. The directory never sees "
    + "model weights or patient data, and training keeps going if it goes down."],
  ["What the organiser can't do",
    "See patient data: it never leaves a hospital. Hold a hospital's keys: a hospital that joins with a code "
    + "makes its own on its own computer. Forge a hospital's update: the neighbours check its signature. The "
    + "dashboard's credential for a node opens that node and nothing else."],
];

// The public "How it works" page (/how-it-works): what MedChain does, in four steps and the two figures
// from docs/figures. Static: no session, no API call, no live data.
export default function HowItWorks() {
  return (
    <PublicPage path={HOW_IT_WORKS} testId="how-it-works">
      <section className="section">
        <div className="page guide">
          <SectionHeading eyebrow="How it works" title="Train together, data stays home"
            tagline="one model, many hospitals, no shared records" />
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
              One Q-GADMM round on a three-hospital chain: only these small packets travel between neighbours.
            </figcaption>
          </figure>
        </div>
      </section>
      <section className="section">
        <div className="page guide">
          <SectionHeading eyebrow="Trust" title="What it does and doesn't share" />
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
            <Link className="pill pill--secondary" to={SIGN_IN}>Sign in</Link>
          </div>
        </div>
      </section>
    </PublicPage>
  );
}
