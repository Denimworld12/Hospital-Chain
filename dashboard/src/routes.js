// The UI's routes, by path (the server answers every non-API path with index.html, so a reload or a
// shared link lands on the same page). Pure functions only: no React, no window, so node --test covers them.
//
// Public pages (no session, no /api or /ws call): "/", "/how-it-works", "/join", "/signin" and the read-only demo
// under /demo, which shows a demo hub's simulated network (its public /demo/ws, server/demo-hub.js) instead of
// the live snapshot.
// The organiser's console lives under /app and needs the organiser's session; the server refuses /api and /ws
// without one, whatever page the browser is on.
// A path that is none of these is a not-found page with a way home, never a blank page.

export const LANDING = "/";
export const SIGN_IN = "/signin";
export const HOW_IT_WORKS = "/how-it-works";
export const JOIN = "/join";

// The public guide pages, by path: static pages anyone may open, with no live data.
export const GUIDE_PAGES = [
  { path: HOW_IT_WORKS, kind: "how-it-works", label: "How it works" },
  { path: JOIN, kind: "join", label: "Join as a hospital" },
];
export const APP = "/app";
export const DEMO = "/demo";

// The organiser console's five tabs. Network is home. Each tab holds one or more pages (by page key, which
// App.jsx mounts); a tab of more than one page shows them under the tab bar, and the tab's own path is its first.
export const APP_TABS = [
  {
    key: "network", label: "Network", path: "/app/network",
    pages: [
      { path: "/app/network", page: "network", label: "Members" },
      { path: "/app/network/join-codes", page: "join-codes", label: "Join codes" },
    ],
  },
  {
    key: "runs", label: "Runs", path: "/app/runs",
    // one page: the next or live run, how the last one ended, and the history (pages/Runs.jsx). The old training
    // monitor showed each hospital's curves, which the organiser does not see; it and the communication page stay
    // in the demo only (DEMO_ROUTES)
    pages: [{ path: "/app/runs", page: "runs", label: "Runs" }],
  },
  { key: "models", label: "Models", path: "/app/models", pages: [{ path: "/app/models", page: "models", label: "Models" }] },
  {
    key: "security", label: "Security", path: "/app/security",
    pages: [{ path: "/app/security", page: "security", label: "Security" }],
  },
  { key: "settings", label: "Settings", path: "/app/settings", pages: [{ path: "/app/settings", page: "settings", label: "Settings" }] },
];

// Where the console opens: its home tab.
export const APP_HOME = APP_TABS[0].path;

// Every console page, with the tab it sits under.
export const APP_ROUTES = APP_TABS.flatMap((t) => t.pages.map((p) => ({ ...p, tab: t.key })));

// The console's addresses before the five tabs, each sent on to the page's new home, so a bookmark, a shared
// link or a link inside a page keeps working. The Overview, Topology and Nodes pages are retired into the Network
// tab (its member table, training order and Remove; signed check-ins moved to Security), so their addresses open it.
// The risk assessment page is gone from the hub (patient readings must not travel to another hospital's computer):
// its old addresses open Models, where it used to sit.
export const MOVED = {
  "/app": "/app/network",
  "/app/topology": "/app/network",
  "/app/nodes": "/app/network",
  "/app/network/topology": "/app/network",
  "/app/network/nodes": "/app/network",
  "/app/join-codes": "/app/network/join-codes",
  "/app/training": "/app/runs",
  "/app/communication": "/app/runs",
  "/app/runs/communication": "/app/runs",
  "/app/assessment": "/app/models",
  "/app/models/assessment": "/app/models",
  "/app/audit": "/app/security",
  "/app/security/check-ins": "/app/security",
};

const routeAt = (path) => APP_ROUTES.find((r) => r.path === path);

// The tab a console path belongs to, or null for a path that is no console page.
export function tabOf(path) {
  const route = routeAt(path);
  return route ? APP_TABS.find((t) => t.key === route.tab) : null;
}

// The page key a console path shows, or null.
export function pageOf(path) {
  return routeAt(path)?.page || null;
}

// The demo's pages, each by the page key it shows (page). The animated topology is its home: the console's quiet
// training-order diagram replaced it, and its flying envelopes are a showcase, kept for the demo only. No Network
// tab (its next steps and Remove are the organiser's), no join codes and no risk assessment (patient inputs go to
// a live hospital node): a demo hub has none of them. Its audit page is the raw journal of a recorded run. /demo/nodes keeps its address for links already shared.
export const DEMO_ROUTES = [
  { path: DEMO, page: "topology", label: "Topology" },
  { path: `${DEMO}/nodes`, page: "check-ins", label: "Signed check-ins" },
  { path: `${DEMO}/training`, page: "training", label: "Training monitor" },
  { path: `${DEMO}/communication`, page: "communication", label: "Communication" },
  { path: `${DEMO}/audit`, page: "audit", label: "Audit log" },
];

// The old hash routes (#/training, ...), so a bookmark from before /app keeps working: each opens the page's
// new home. (#/ was the topology page before the Overview took /app; both are the Network tab now.)
const LEGACY_HASH = {
  ...Object.fromEntries(Object.entries(MOVED).map(([old, now]) => [`#${old.slice(APP.length) || "/"}`, now])),
  "#/": MOVED["/app/topology"],
};

const trim = (path) => (path.length > 1 ? path.replace(/\/+$/, "") : path);

// Where a sign-in may send the browser afterwards: only a page of the console (an old address counts as its new
// home), never another site.
export function safeNext(next) {
  if (typeof next !== "string" || !next.startsWith(APP)) return APP_HOME;
  const path = trim(next.split(/[?#]/)[0]);
  const now = MOVED[path] || path;
  return routeAt(now) ? now : APP_HOME;
}

export function signInFor(path) {
  const next = safeNext(path);
  return next === APP_HOME ? SIGN_IN : `${SIGN_IN}?next=${encodeURIComponent(next)}`;
}

// Where a not-found page sends the visitor: back into the demo under /demo, the landing page elsewhere.
// (Under /app the console shows its own not-found page, inside the console, with the way back to Network.)
export function homeFor(path) {
  return path === DEMO || path.startsWith(`${DEMO}/`)
    ? { to: DEMO, label: "Back to the demo" }
    : { to: LANDING, label: "Go to the home page" };
}

// What to render for a location: { kind: "landing" | "how-it-works" | "join" | "signin" | "demo" | "app" |
// "not-found", path }, or { redirect } for an address that moved. An "app" path that is no console page carries
// notFound: the console shows its not-found page, after the sign-in gate.
// It does not know whether anyone is signed in; the gate decides that for "signin" and "app".
export function resolve(pathname, hash = "") {
  const path = trim(pathname || "/");
  if (path === LANDING && LEGACY_HASH[hash]) return { redirect: LEGACY_HASH[hash] };
  if (path === LANDING) return { kind: "landing", path };
  const guide = GUIDE_PAGES.find((g) => g.path === path);
  if (guide) return { kind: guide.kind, path };
  if (path === SIGN_IN) return { kind: "signin", path };
  if (path === DEMO || path.startsWith(`${DEMO}/`)) {
    return DEMO_ROUTES.some((r) => r.path === path) ? { kind: "demo", path } : { kind: "not-found", path };
  }
  if (path === APP || path.startsWith(`${APP}/`)) {
    if (MOVED[path]) return { redirect: MOVED[path] };
    return routeAt(path) ? { kind: "app", path } : { kind: "app", path, notFound: true };
  }
  return { kind: "not-found", path };
}
