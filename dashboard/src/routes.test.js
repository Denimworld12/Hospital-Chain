// node --test: the UI's routes (src/routes.js): public pages, the organiser console's five tabs under /app, the old
// addresses that moved, the old hash links, and the not-found page for everything else.

import { test } from "node:test";
import assert from "node:assert/strict";
import {
  APP_HOME, APP_ROUTES, APP_TABS, DEMO_ROUTES, GUIDE_PAGES, MOVED, homeFor, pageOf, resolve, safeNext, signInFor, tabOf,
} from "./routes.js";

test("the landing page and the sign-in page are public pages", () => {
  assert.deepEqual(resolve("/"), { kind: "landing", path: "/" });
  assert.deepEqual(resolve("/signin"), { kind: "signin", path: "/signin" });
  assert.deepEqual(resolve("/signin/"), { kind: "signin", path: "/signin" });
});

test("the How it works and Join as a hospital guides are public pages", () => {
  assert.deepEqual(GUIDE_PAGES.map((g) => g.path), ["/how-it-works", "/join"]);
  assert.deepEqual(resolve("/how-it-works"), { kind: "how-it-works", path: "/how-it-works" });
  assert.deepEqual(resolve("/how-it-works/"), { kind: "how-it-works", path: "/how-it-works" });
  assert.deepEqual(resolve("/join"), { kind: "join", path: "/join" });
  assert.deepEqual(resolve("/join/"), { kind: "join", path: "/join" });
  assert.deepEqual(resolve("/join/extra"), { kind: "not-found", path: "/join/extra" });
  // a guide is never where a sign-in goes on to, and never a console page
  for (const g of GUIDE_PAGES) assert.equal(safeNext(g.path), APP_HOME);
});

test("the console has five tabs, Network first and home", () => {
  assert.deepEqual(APP_TABS.map((t) => [t.label, t.path]), [
    ["Network", "/app/network"], ["Runs", "/app/runs"], ["Models", "/app/models"], ["Security", "/app/security"],
    ["Settings", "/app/settings"],
  ]);
  assert.equal(APP_HOME, "/app/network");
  // a tab's own path is its first page
  for (const t of APP_TABS) assert.equal(t.pages[0].path, t.path, t.key);
});

test("every console page lives under its tab; the risk assessment page is gone from the hub", () => {
  assert.deepEqual(APP_ROUTES.map((r) => [r.path, r.page]), [
    ["/app/network", "network"], ["/app/network/join-codes", "join-codes"],
    ["/app/runs", "runs"],
    ["/app/models", "models"],
    ["/app/security", "security"],
    ["/app/settings", "settings"],
  ]);
  for (const retired of ["overview", "topology", "nodes"]) {
    assert.ok(!APP_ROUTES.some((r) => r.page === retired), `no console page "${retired}"`);
  }
  for (const r of APP_ROUTES) {
    assert.ok(r.path.startsWith(`/app/${r.tab}`), r.path);
    assert.deepEqual(resolve(r.path), { kind: "app", path: r.path });
    assert.equal(pageOf(r.path), r.page);
  }
  assert.equal(new Set(APP_ROUTES.map((r) => r.path)).size, APP_ROUTES.length);
  assert.deepEqual(resolve("/app/network/"), { kind: "app", path: "/app/network" });
  assert.deepEqual(resolve("/app/runs/"), { kind: "app", path: "/app/runs" });
});

test("every old console address goes to the page's new home", () => {
  assert.deepEqual(MOVED, {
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
  });
  for (const [old, now] of Object.entries(MOVED)) {
    assert.deepEqual(resolve(old), { redirect: now }, old);
    assert.deepEqual(resolve(`${old}/`), { redirect: now }, `${old}/`);
    // the new home is a real page, and it shows the same page the old address did
    assert.deepEqual(resolve(now), { kind: "app", path: now }, now);
  }
  // the training monitor and the communication page were folded into Runs: their old addresses open it
  assert.equal(pageOf(MOVED["/app/training"]), "runs");
  assert.equal(pageOf(MOVED["/app/communication"]), "runs");
  assert.equal(pageOf(MOVED["/app/runs/communication"]), "runs");
  assert.equal(pageOf(MOVED["/app/audit"]), "security");
  // the risk assessment page's addresses, from before and after the five tabs, land on Models, which says where it went
  assert.equal(pageOf(MOVED["/app/assessment"]), "models");
  assert.equal(pageOf(MOVED["/app/models/assessment"]), "models");
  assert.ok(!APP_ROUTES.some((r) => r.page === "assessment"), "no console page relays patient inputs");
  assert.equal(pageOf(MOVED["/app/join-codes"]), "join-codes");
  // the retired pages' addresses, old and R2's, all open the Network tab
  for (const old of ["/app", "/app/topology", "/app/nodes", "/app/network/topology", "/app/network/nodes"]) {
    assert.equal(pageOf(MOVED[old]), "network", old);
  }
});

test("the active tab is the tab of the page shown, its sub-pages included", () => {
  assert.equal(tabOf("/app/network").key, "network");
  assert.equal(tabOf("/app/security/check-ins").key, "security");
  assert.equal(tabOf("/app/network/topology"), null, "a retired page has no tab of its own (it redirects)");
  assert.equal(tabOf("/app/network/join-codes").key, "network");
  assert.equal(tabOf("/app/runs").key, "runs");
  assert.equal(tabOf("/app/models").key, "models");
  assert.equal(tabOf("/app/security").key, "security");
  assert.equal(tabOf("/app/settings").key, "settings");
  // no tab for a page that is not there
  assert.equal(tabOf("/app/nope"), null);
  assert.equal(tabOf("/app/network/nope"), null);
  assert.equal(pageOf("/app/nope"), null);
});

test("the read-only demo is public, under /demo, with only the pages that show the run", () => {
  assert.deepEqual(DEMO_ROUTES.map((r) => r.path), ["/demo", "/demo/nodes", "/demo/training", "/demo/communication", "/demo/audit"]);
  for (const { path } of DEMO_ROUTES) assert.deepEqual(resolve(path), { kind: "demo", path });
  // each stands for the console page it replays: the topology is the demo's home, /demo/nodes shows the signed
  // check-ins, and there is no Network tab
  assert.deepEqual(DEMO_ROUTES.map((r) => r.page), ["topology", "check-ins", "training", "communication", "audit"]);
  // the training monitor (each hospital's curves) and the communication page are the demo's only: the organiser's
  // Runs tab shows each hospital's status, never its curves. The audit journal and the signed check-ins are demo-only
  // too: the console's Security tab tells the same story in sentences
  for (const r of DEMO_ROUTES) {
    assert.ok(APP_ROUTES.some((a) => a.page === r.page) || ["topology", "training", "communication", "audit", "check-ins"].includes(r.page), r.page);
  }
  assert.ok(!APP_ROUTES.some((a) => ["training", "communication"].includes(a.page)));
  assert.deepEqual(resolve("/demo/"), { kind: "demo", path: "/demo" });
  // signing in never sends the browser on to the demo
  assert.equal(safeNext("/demo/nodes"), APP_HOME);
});

test("an unknown page is a not-found page, never a blank page or a silent jump", () => {
  // the public site and the demo: a not-found page with the way home
  for (const path of ["/nope", "/application", "/nodes", "/demos", "/demo/does-not-exist", "/demo/join-codes",
    "/demo/assessment", "/demo/nodes/x"]) {
    assert.deepEqual(resolve(path), { kind: "not-found", path }, path);
  }
  assert.deepEqual(resolve("/nope/"), { kind: "not-found", path: "/nope" });
  // the console: its own not-found page, behind the sign-in gate
  for (const path of ["/app/nope", "/app/invite", "/app/network/nope", "/app/runs/1", "/app/settings/x"]) {
    assert.deepEqual(resolve(path), { kind: "app", path, notFound: true }, path);
  }
  assert.deepEqual(resolve(""), { kind: "landing", path: "/" });
});

test("a not-found page leads back into the demo under /demo, and to the landing page elsewhere", () => {
  assert.deepEqual(homeFor("/demo/does-not-exist"), { to: "/demo", label: "Back to the demo" });
  assert.deepEqual(homeFor("/demo"), { to: "/demo", label: "Back to the demo" });
  assert.deepEqual(homeFor("/nope"), { to: "/", label: "Go to the home page" });
  assert.deepEqual(homeFor("/demos"), { to: "/", label: "Go to the home page" });
});

test("a bookmark of an old hash page opens that page's new home", () => {
  assert.deepEqual(resolve("/", "#/"), { redirect: "/app/network" }); // #/ was the topology page
  assert.deepEqual(resolve("/", "#/nodes"), { redirect: "/app/network" });
  assert.deepEqual(resolve("/", "#/training"), { redirect: "/app/runs" });
  assert.deepEqual(resolve("/", "#/join-codes"), { redirect: "/app/network/join-codes" });
  assert.deepEqual(resolve("/", "#/audit"), { redirect: "/app/security" });
  assert.deepEqual(resolve("/", "#/something-else"), { kind: "landing", path: "/" });
});

test("after signing in the browser only goes on to a console page, never another site", () => {
  assert.equal(safeNext("/app/network/join-codes"), "/app/network/join-codes");
  assert.equal(safeNext("/app/network/nodes"), "/app/network");
  assert.equal(safeNext("/app/runs?x=1#y"), "/app/runs");
  // an old address goes on to its new home
  assert.equal(safeNext("/app/nodes"), "/app/network");
  assert.equal(safeNext("/app/audit/"), "/app/security");
  for (const bad of [null, undefined, "", "/", "/signin", "//evil.example/app", "https://evil.example/app",
    "/app/../signin", "/appx", "/app/nope", "javascript:alert(1)"]) {
    assert.equal(safeNext(bad), APP_HOME, String(bad));
  }
});

test("a signed-out visit to a console page goes to sign in, and comes back to that page", () => {
  assert.equal(signInFor("/app/network"), "/signin");
  assert.equal(signInFor("/app"), "/signin");
  assert.equal(signInFor("/app/network/join-codes"), "/signin?next=%2Fapp%2Fnetwork%2Fjoin-codes");
  assert.equal(signInFor("/app/join-codes"), "/signin?next=%2Fapp%2Fnetwork%2Fjoin-codes");
  assert.equal(safeNext(new URLSearchParams("next=%2Fapp%2Fruns").get("next")), "/app/runs");
});
