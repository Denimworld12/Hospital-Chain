import favicon from "@assets/favicon.svg";
import { Link } from "../router.js";
import { GUIDE_PAGES, SIGN_IN } from "../routes.js";
import { isDemoHub } from "../hub.js";
import { SkipLink } from "./ui.jsx";

// The frame of a public guide page (/how-it-works, /join): the site's top bar, the page, and a footer.
// Like the landing page it needs no session and calls no API: static content only. On the public demo hub
// (demoHub) there is nothing to sign in to, so no Sign in.
export default function PublicPage({ path, testId, children, demoHub = isDemoHub() }) {
  return (
    <>
      <SkipLink />
      <header className="topbar">
        <div className="page topbar__inner">
          <Link className="brand" to="/">
            <img src={favicon} alt="" width="28" height="28" />
            <span>MedChain</span>
          </Link>
          <nav className="nav" aria-label="Site">
            {GUIDE_PAGES.map((g) => (
              <Link
                key={g.path}
                to={g.path}
                className={`nav__item${g.path === path ? " nav__item--active" : ""}`}
                aria-current={g.path === path ? "page" : undefined}
              >
                {g.label}
              </Link>
            ))}
            {!demoHub && <Link className="nav__item" to={SIGN_IN}>Sign in</Link>}
          </nav>
        </div>
      </header>
      <main data-testid={testId} id="main" tabIndex={-1}>{children}</main>
      <footer className="footer">
        <div className="page">
          A research network on public UCI heart-disease data, not a clinical product. &quot;Chain&quot; is the
          order the hospitals train in, not a blockchain.
        </div>
      </footer>
    </>
  );
}
