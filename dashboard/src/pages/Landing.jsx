import favicon from "@assets/favicon.svg";
import hospital from "@assets/hospital-building-sm.svg";
import network from "@assets/network-chain.svg";
import Hero from "../components/Hero.jsx";
import { Eyebrow, Illustration, SectionHeading, SkipLink, WaveDivider } from "../components/ui.jsx";
import { ACTIONS, DEMO_HUB_ORGANISER, HONEST_LIMITS, NAV, PROOF, STEPS, WAYS_IN, action } from "../landing.js";
import { SET_UP_A_HUB, isDemoHub } from "../hub.js";
import { Link } from "../router.js";
import { HOW_IT_WORKS, SIGN_IN } from "../routes.js";
import "./Landing.css";

const pillClass = { primary: "pill pill--primary", secondary: "pill pill--secondary", link: "landing__link" };

// A way in. One whose page is not built yet (no address) is a plain label, never a link that goes nowhere; one on
// another site (the hosted demo) is a plain link.
function ActionLink({ id, className }) {
  const a = action(id);
  if (!a.to) {
    return <span className="tag landing__soon" data-action={a.id}>{a.label}</span>;
  }
  if (/^https:\/\//.test(a.to)) {
    return <a className={className || pillClass[a.variant]} href={a.to} data-action={a.id}>{a.label}</a>;
  }
  return (
    <Link className={className || pillClass[a.variant]} to={a.to} data-action={a.id}>
      {a.label}
    </Link>
  );
}

// The public front page at "/": what MedChain is, and the four ways in (joining as a hospital, how it
// works, the demo, signing in). It needs no session and calls no API: it shows no live data and has no
// form, so it works for anyone who opens the hub's address. Its words live in landing.js. On the public demo hub
// (demoHub) there is nothing to sign in to: no Sign in, and the organiser's card points to setting up a hub.
export default function Landing({ demoHub = isDemoHub() }) {
  const ways = demoHub ? WAYS_IN.map((w) => (w.id === "signin" ? { ...w, ...DEMO_HUB_ORGANISER, id: "own-hub" } : w)) : WAYS_IN;
  return (
    <>
      <SkipLink />
      <header className="topbar">
        <div className="page topbar__inner">
          <Link className="brand" to="/">
            <img src={favicon} alt="" width="28" height="28" />
            <span>MedChain</span>
          </Link>
          <nav className="nav landing__nav" aria-label="Site">
            {NAV.map((n) => (
              <Link key={n.to} className="nav__item" to={n.to}>{n.label}</Link>
            ))}
            {!demoHub && <Link className="pill pill--primary landing__signin" to={SIGN_IN} data-action="signin-top">Sign in</Link>}
          </nav>
        </div>
      </header>
      <main className="landing" data-testid="landing" id="main" tabIndex={-1}>
        <Hero>
          <div className="hero__actions">
            {ACTIONS.filter((a) => a.id !== "signin").map((a) => <ActionLink key={a.id} id={a.id} />)}
          </div>
          <p className="note landing__limits" data-testid="honest-limits">{HONEST_LIMITS}</p>
        </Hero>
        <WaveDivider fill="var(--color-pure-white)" />

        <section className="section section--white" aria-labelledby="landing-steps">
          <Illustration src={network} rotate={-6} className="landing__illo landing__illo--network" />
          <div className="page">
            <SectionHeading eyebrow="How it works, in four steps" title={<span id="landing-steps">Train together. Data stays home.</span>} />
            <ol className="landing__steps">
              {STEPS.map((s, i) => (
                <li key={s.title} className="card landing__step">
                  <span className="landing__step-n" aria-hidden="true">{i + 1}</span>
                  <h3 className="landing__step-title">{s.title}</h3>
                  <p>{s.body}</p>
                </li>
              ))}
            </ol>
            <p className="landing__more">
              <ActionLink id="how" className="landing__link" />
              <span aria-hidden="true"> &rarr;</span> the architecture, the round, and what the organiser can and cannot do.
            </p>
          </div>
        </section>

        <section className="section landing__proof" aria-label="What we measured and how it is built">
          <div className="page landing__proof-grid">
            {PROOF.map((p) => (
              <div key={p.label} className="landing__fact">
                <p className="landing__figure">{p.figure}</p>
                <Eyebrow>{p.label}</Eyebrow>
                <p className="landing__fact-body">{p.body}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="section section--white" aria-labelledby="landing-ways">
          <Illustration src={hospital} rotate={5} className="landing__illo landing__illo--hospital" />
          <div className="page">
            <SectionHeading eyebrow="Pick your path" title={<span id="landing-ways">Where do you start?</span>} />
            <div className="landing__ways">
              {ways.map((w) => (
                <article key={w.id} className="card landing__way">
                  <Eyebrow>{w.eyebrow}</Eyebrow>
                  <h3 className="landing__way-title">{w.title}</h3>
                  <p>{w.body}</p>
                  {w.id === "own-hub" ? (
                    <a className="pill pill--secondary" href={SET_UP_A_HUB} data-action="own-hub">{w.label}</a>
                  ) : (
                    <ActionLink id={w.id} className={w.id === "join" ? "pill pill--primary" : "pill pill--secondary"} />
                  )}
                </article>
              ))}
            </div>
          </div>
        </section>
      </main>
      <footer className="footer">
        <div className="page">
          <p className="landing__footnote">
            Training never sends a patient row anywhere. Signed model updates go to neighbouring hospitals, and the
            organiser&apos;s hub also gets training numbers, a signed proof of where each node runs and, once a run has
            finished, the agreed model&apos;s weights: <Link to={HOW_IT_WORKS}>what leaves a hospital</Link>. In this research release each
            hospital&apos;s rows are a slice of the public UCI data, which the hub hands out when the hospital joins.
            Hospitals join with the one-time code their organiser sends them, typed into the installer on their own
            computer, never into this site.
          </p>
        </div>
      </footer>
    </>
  );
}
