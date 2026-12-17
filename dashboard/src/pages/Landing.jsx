import favicon from "@assets/favicon.svg";
import Hero from "../components/Hero.jsx";
import { WaveDivider } from "../components/ui.jsx";
import { Link } from "../router.js";
import { SIGN_IN } from "../routes.js";

// The public front page at "/": what MedChain is, and the way in. It needs no session and calls no
// API (it shows no live data), so it works for anyone who opens the hub's address.
// A placeholder for now: the landing page's own sections and actions come later.
export default function Landing() {
  return (
    <>
      <header className="topbar">
        <div className="page topbar__inner">
          <Link className="brand" to="/">
            <img src={favicon} alt="" width="28" height="28" />
            <span>MedChain</span>
          </Link>
          <nav className="nav" aria-label="Site">
            <Link className="nav__item" to={SIGN_IN}>Sign in</Link>
          </nav>
        </div>
      </header>
      <main data-testid="landing">
        <Hero>
          <div className="hero__actions">
            <Link className="pill pill--primary" to={SIGN_IN}>Sign in</Link>
          </div>
        </Hero>
        <WaveDivider fill="var(--color-pure-white)" />
      </main>
      <footer className="footer">
        <div className="page">
          Patient records never leave a hospital: only model updates travel, between neighbouring hospitals.
          Hospitals join with the one-time code their organiser sends them, typed into the installer on their
          own computer, never into this site.
        </div>
      </footer>
    </>
  );
}
