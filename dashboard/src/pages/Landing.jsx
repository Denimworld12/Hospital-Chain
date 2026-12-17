import favicon from "@assets/favicon.svg";
import hospital from "@assets/hospital-building-sm.svg";
import network from "@assets/network-chain.svg";
import Hero from "../components/Hero.jsx";
import { Eyebrow, Illustration, SectionHeading, WaveDivider } from "../components/ui.jsx";
import { ACTIONS, HONEST_LIMITS, NAV, PROOF, STEPS, WAYS_IN, action } from "../landing.js";
import { Link } from "../router.js";
import { SIGN_IN } from "../routes.js";
import "./Landing.css";

const pillClass = { primary: "pill pill--primary", secondary: "pill pill--secondary", link: "landing__link" };

function ActionLink({ id, className }) {
  const a = action(id);
  return (
    <Link className={className || pillClass[a.variant]} to={a.to} data-action={a.id}>
      {a.label}
    </Link>
  );
}

// The public front page at "/": what MedChain is, and the four ways in (how it works, the demo, joining
// as a hospital, signing in). It needs no session and calls no API: it shows no live data and has no
// form, so it works for anyone who opens the hub's address. Its words live in landing.js.
export default function Landing() {
  return (
    <>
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
            <Link className="pill pill--primary landing__signin" to={SIGN_IN} data-action="signin-top">Sign in</Link>
          </nav>
        </div>
      </header>
      <main data-testid="landing">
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

        <section className="section landing__proof" aria-label="What the network guarantees">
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
            <SectionHeading eyebrow="Three ways in" title={<span id="landing-ways">Where do you start?</span>} />
            <div className="landing__ways">
              {WAYS_IN.map((w) => (
                <article key={w.id} className="card landing__way">
                  <Eyebrow>{w.eyebrow}</Eyebrow>
                  <h3 className="landing__way-title">{w.title}</h3>
                  <p>{w.body}</p>
                  <ActionLink id={w.id} className={w.id === "demo" ? "pill pill--primary" : "pill pill--secondary"} />
                </article>
              ))}
            </div>
          </div>
        </section>
      </main>
      <footer className="footer">
        <div className="page">
          <p className="landing__footnote">
            Patient records never leave a hospital: only model updates travel, between neighbouring hospitals.
            Hospitals join with the one-time code their organiser sends them, typed into the installer on their
            own computer, never into this site.
          </p>
        </div>
      </footer>
    </>
  );
}
