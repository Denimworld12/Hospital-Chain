import favicon from "@assets/favicon.svg";
import { Link } from "../router.js";
import { DEMO_ROUTES } from "../routes.js";
import { SkipLink } from "./ui.jsx";
import "../demo.css";

// The read-only demo's frame (/demo): its header (a skip link, the brand, its pages in one row, the Demo badge) and,
// on a phone, the same pages in a bar at the bottom of the screen instead of the header's row (demo.css), so the
// first chart is not pushed below the fold. No organiser groups, no sign out.

const svg = (children) => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    {children}
  </svg>
);

// Each demo page's short name and drawing for the phone's bottom bar, by its page key (routes.js DEMO_ROUTES).
const PHONE = {
  topology: ["Network", svg(<><circle cx="4" cy="14" r="2.5" /><circle cx="12" cy="8" r="2.5" /><circle cx="20" cy="14" r="2.5" /><path d="M6 12.5 10 9.5M14 9.5l4 3" /></>)],
  "check-ins": ["Check-ins", svg(<><path d="M12 3 4.5 6v6c0 4.5 3.2 7.8 7.5 9 4.3-1.2 7.5-4.5 7.5-9V6z" /><path d="m9 12 2 2 4-4" /></>)],
  training: ["Training", svg(<><path d="M3 17l5-6 4 3 6-8" /><path d="M3 21h18" /></>)],
  communication: ["Updates", svg(<><rect x="3" y="6" width="18" height="12" rx="1" /><path d="m3 7 9 6 9-6" /></>)],
  audit: ["Audit log", svg(<><path d="M6 3h9l3 3v15H6z" /><path d="M9 10h6M9 14h6M9 18h4" /></>)],
};

function PageLinks({ route, phone = false }) {
  return DEMO_ROUTES.map((r) => {
    const here = route === r.path;
    return (
      <Link key={r.path} to={r.path} data-page={r.page}
        className={phone ? `demo-bottom-bar__item${here ? " demo-bottom-bar__item--active" : ""}`
          : `nav__item${here ? " nav__item--active" : ""}`}
        aria-current={here ? "page" : undefined}>
        {phone && PHONE[r.page]?.[1]}
        {phone ? <span>{PHONE[r.page]?.[0] || r.label}</span> : r.label}
      </Link>
    );
  });
}

export function DemoHeader({ route, connection, realHub = false }) {
  return (
    <>
      <SkipLink />
      <header className="topbar demo-topbar">
        <div className="page topbar__inner">
          <Link className="brand" to="/">
            <img src={favicon} alt="" width="28" height="28" />
            <span>MedChain</span>
          </Link>
          {!realHub && (
            <nav className="nav demo-nav" aria-label="Demo pages" data-testid="demo-nav">
              <PageLinks route={route} />
            </nav>
          )}
          {!realHub && (
            <span className={`live live--${connection === "live" ? "demo" : connection}`}>
              {connection === "live" ? "Demo" : connection}
            </span>
          )}
        </div>
      </header>
    </>
  );
}

// The phone's bottom bar: the demo's pages, each a drawing over its short name. Hidden above phone width.
export function DemoBottomBar({ route }) {
  return (
    <nav className="demo-bottom-bar" aria-label="Demo pages (phone)" data-testid="demo-bottom-bar">
      <PageLinks route={route} phone />
    </nav>
  );
}
