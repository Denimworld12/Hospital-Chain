import favicon from "@assets/favicon.svg";
import { Status } from "../ui/index.js";
import { Link } from "../router.js";
import { APP_HOME, APP_TABS, tabOf } from "../routes.js";
import { connectionNote, runChip } from "../shell.js";

// The organiser console's frame: the header (brand, the five tabs, the run chip, who is signed in), the pages of
// the current tab under it, and on a phone a bottom tab bar in place of the header's tabs (styles.css, "Console
// shell"). It knows the routes and the run's state, never a page's content.

const svg = (children) => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    {children}
  </svg>
);

// One drawing per tab, for the phone's bottom bar (the words always sit under it).
export const TAB_ICONS = {
  network: svg(<>
    <circle cx="5" cy="12" r="2.5" /><circle cx="12" cy="5" r="2.5" /><circle cx="19" cy="12" r="2.5" />
    <circle cx="12" cy="19" r="2.5" /><path d="M7 10.5 10 7M14 7l3 3.5M17 13.5 14 17M10 17l-3-3.5" />
  </>),
  runs: svg(<><path d="M3 17l5-6 4 3 6-8" /><path d="M15 6h3v3" /><path d="M3 21h18" /></>),
  models: svg(<><path d="M12 3 20 7.5v9L12 21l-8-4.5v-9z" /><path d="M4 7.5 12 12l8-4.5M12 12v9" /></>),
  security: svg(<><path d="M12 3 4.5 6v6c0 4.5 3.2 7.8 7.5 9 4.3-1.2 7.5-4.5 7.5-9V6z" /><path d="m9 12 2 2 4-4" /></>),
  settings: svg(<>
    <circle cx="12" cy="12" r="3" />
    <path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1" />
  </>),
};

const initials = (name) => (name || "").replace(/[^A-Za-z0-9]/g, "").slice(0, 2).toUpperCase() || "?";

// The tab links, in the header (desktop) or the bottom bar (phone). The current tab is marked aria-current="page"
// on its own page and "true" on its other pages, so it reads as the current section either way.
function TabLinks({ route, phone = false }) {
  const current = tabOf(route);
  return APP_TABS.map((t) => {
    const here = current?.key === t.key;
    return (
      <Link key={t.key} to={t.path} data-tab={t.key}
        className={`console-tabs__item${here ? " console-tabs__item--active" : ""}`}
        aria-current={here ? (route === t.path ? "page" : "true") : undefined}>
        {phone && TAB_ICONS[t.key]}
        <span>{t.label}</span>
      </Link>
    );
  });
}

// The run chip: the run's state in words on every page, a link to Runs (where Start, Pause and Stop live).
export function RunChip({ snapshot, connection }) {
  const chip = runChip(snapshot, connection);
  const note = connectionNote(connection);
  return (
    <span className="run-chip-wrap">
      <Link className="run-chip" to="/app/runs" data-testid="run-chip" data-tone={chip.tone}
        aria-label={`Run: ${chip.label}. Open Runs`}>
        <Status tone={chip.tone} label={chip.label} />
      </Link>
      {note && snapshot && <Status className="run-chip__note" tone="attention" label={note} live data-testid="connection-note" />}
    </span>
  );
}

export function ConsoleHeader({ route, snapshot, connection, username, onLogout }) {
  return (
    <header className="console-header">
      <div className="page console-header__inner">
        <Link className="brand console-header__brand" to={APP_HOME}>
          <img src={favicon} alt="" width="28" height="28" />
          <span>MedChain</span>
        </Link>
        <nav className="console-tabs" aria-label="Console sections" data-testid="console-tabs">
          <TabLinks route={route} />
        </nav>
        <div className="console-header__right">
          <RunChip snapshot={snapshot} connection={connection} />
          <span className="console-user" title={`Signed in as ${username}`}>
            <span className="console-user__avatar" aria-hidden="true">{initials(username)}</span>
            <span className="console-user__name">{username}</span>
          </span>
          <button type="button" className="ui-btn ui-btn--text console-header__logout" onClick={onLogout}>
            Sign out
          </button>
        </div>
      </div>
    </header>
  );
}

// The pages of the current tab, under the header (only for a tab of more than one page).
export function TabPages({ route }) {
  const tab = tabOf(route);
  if (!tab || tab.pages.length < 2) return null;
  return (
    <nav className="subnav" aria-label={`${tab.label} pages`} data-testid="tab-pages">
      <div className="page subnav__inner">
        {tab.pages.map((p) => (
          <Link key={p.path} to={p.path} className={`subnav__item${route === p.path ? " subnav__item--active" : ""}`}
            aria-current={route === p.path ? "page" : undefined}>
            {p.label}
          </Link>
        ))}
      </div>
    </nav>
  );
}

// The phone's bottom tab bar: the same five tabs, each a drawing over its name. Hidden above phone width.
export function BottomBar({ route }) {
  return (
    <nav className="console-bottom-bar" aria-label="Console sections (phone)" data-testid="bottom-bar">
      <TabLinks route={route} phone />
    </nav>
  );
}
