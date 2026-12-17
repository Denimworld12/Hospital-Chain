// The UI's routes, by path (the server answers every non-API path with index.html, so a reload or a
// shared link lands on the same page). Pure functions only: no React, no window, so node --test covers them.
//
// Public pages (no session, no /api or /ws call): "/", "/how-it-works", "/join" and "/signin".
// The dashboard lives under /app and needs the organiser's session; the server refuses /api and /ws
// without one, whatever page the browser is on.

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

// The dashboard's pages in groups: the top bar shows the groups, and a group of more than one page shows
// its pages under it. /app is the Overview (what is happening and what to do next).
export const APP_GROUPS = [
  { label: "Overview", routes: [{ path: "/app", label: "Overview" }] },
  { label: "Network", routes: [{ path: "/app/topology", label: "Topology" }, { path: "/app/nodes", label: "Nodes" }] },
  {
    label: "Training",
    routes: [{ path: "/app/training", label: "Training monitor" }, { path: "/app/communication", label: "Communication" }],
  },
  { label: "Hospitals", routes: [{ path: "/app/join-codes", label: "Join codes" }] },
  { label: "Audit", routes: [{ path: "/app/audit", label: "Audit log" }] },
  { label: "Tools", routes: [{ path: "/app/assessment", label: "Risk assessment (demo)" }] },
];

export const APP_ROUTES = APP_GROUPS.flatMap((g) => g.routes);

// The group a dashboard page belongs to (the Overview's for anything else).
export function groupOf(path) {
  return APP_GROUPS.find((g) => g.routes.some((r) => r.path === path)) || APP_GROUPS[0];
}

// The old hash routes (#/training, ...), so a bookmark from before /app keeps working.
// (#/ was the topology page before the Overview took /app.)
const LEGACY_HASH = {
  ...Object.fromEntries(APP_ROUTES.map((r) => [`#${r.path.slice(APP.length) || "/"}`, r.path])),
  "#/": "/app/topology",
};

const trim = (path) => (path.length > 1 ? path.replace(/\/+$/, "") : path);

// Where a sign-in may send the browser afterwards: only a page of the dashboard, never another site.
export function safeNext(next) {
  if (typeof next !== "string" || !next.startsWith(APP)) return APP;
  const path = trim(next.split(/[?#]/)[0]);
  return APP_ROUTES.some((r) => r.path === path) ? path : APP;
}

export function signInFor(path) {
  const next = safeNext(path);
  return next === APP ? SIGN_IN : `${SIGN_IN}?next=${encodeURIComponent(next)}`;
}

// What to render for a location: { kind: "landing" | "how-it-works" | "join" | "signin" | "app", path } or
// { redirect }.
// It does not know whether anyone is signed in; the gate decides that for "signin" and "app".
export function resolve(pathname, hash = "") {
  const path = trim(pathname || "/");
  if (path === LANDING && LEGACY_HASH[hash]) return { redirect: LEGACY_HASH[hash] };
  if (path === LANDING) return { kind: "landing", path };
  const guide = GUIDE_PAGES.find((g) => g.path === path);
  if (guide) return { kind: guide.kind, path };
  if (path === SIGN_IN) return { kind: "signin", path };
  if (path === APP || path.startsWith(`${APP}/`)) {
    return APP_ROUTES.some((r) => r.path === path) ? { kind: "app", path } : { redirect: APP };
  }
  return { redirect: LANDING };
}
