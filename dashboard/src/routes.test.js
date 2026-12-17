// node --test: the UI's routes (src/routes.js): public pages, the dashboard under /app, the old hash links.

import { test } from "node:test";
import assert from "node:assert/strict";
import { APP_GROUPS, APP_ROUTES, DEMO_ROUTES, GUIDE_PAGES, groupOf, resolve, safeNext, signInFor } from "./routes.js";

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
  assert.deepEqual(resolve("/join/extra"), { redirect: "/" });
  // a guide is never where a sign-in goes on to, and never a dashboard page
  for (const g of GUIDE_PAGES) assert.equal(safeNext(g.path), "/app");
});

test("every dashboard page lives under /app", () => {
  assert.deepEqual(APP_ROUTES.map((r) => r.path), [
    "/app", "/app/topology", "/app/nodes", "/app/training", "/app/communication", "/app/join-codes", "/app/audit",
    "/app/assessment",
  ]);
  for (const { path } of APP_ROUTES) assert.deepEqual(resolve(path), { kind: "app", path });
  assert.deepEqual(resolve("/app/"), { kind: "app", path: "/app" });
  assert.deepEqual(resolve("/app/nodes/"), { kind: "app", path: "/app/nodes" });
});

test("the dashboard opens on the Overview, with its pages in groups", () => {
  assert.deepEqual(APP_GROUPS.map((g) => g.label), ["Overview", "Network", "Training", "Hospitals", "Audit", "Tools"]);
  assert.deepEqual(APP_GROUPS[0].routes, [{ path: "/app", label: "Overview" }]);
  assert.equal(groupOf("/app").label, "Overview");
  assert.equal(groupOf("/app/topology").label, "Network");
  assert.equal(groupOf("/app/nodes").label, "Network");
  assert.equal(groupOf("/app/communication").label, "Training");
  assert.equal(groupOf("/app/join-codes").label, "Hospitals");
  assert.equal(groupOf("/app/assessment").label, "Tools");
  assert.equal(groupOf("/app/nope").label, "Overview");
  // every page is in exactly one group
  assert.equal(new Set(APP_ROUTES.map((r) => r.path)).size, APP_ROUTES.length);
});

test("the read-only demo is public, under /demo, with only the pages that show the run", () => {
  assert.deepEqual(DEMO_ROUTES.map((r) => r.path), ["/demo", "/demo/nodes", "/demo/training", "/demo/communication", "/demo/audit"]);
  for (const { path } of DEMO_ROUTES) assert.deepEqual(resolve(path), { kind: "demo", path });
  // each stands for the dashboard page it replays: the topology is the demo's home, and there is no Overview
  assert.deepEqual(DEMO_ROUTES.map((r) => r.app), ["/app/topology", "/app/nodes", "/app/training", "/app/communication", "/app/audit"]);
  assert.deepEqual(resolve("/demo/"), { kind: "demo", path: "/demo" });
  // the organiser's pages are not in the demo
  assert.deepEqual(resolve("/demo/join-codes"), { redirect: "/demo" });
  assert.deepEqual(resolve("/demo/assessment"), { redirect: "/demo" });
  assert.deepEqual(resolve("/demos"), { redirect: "/" });
  // signing in never sends the browser on to the demo
  assert.equal(safeNext("/demo/nodes"), "/app");
});

test("an unknown page goes to the dashboard's home under /app and to the landing page elsewhere", () => {
  assert.deepEqual(resolve("/app/nope"), { redirect: "/app" });
  assert.deepEqual(resolve("/application"), { redirect: "/" });
  assert.deepEqual(resolve("/nodes"), { redirect: "/" });
  assert.deepEqual(resolve(""), { kind: "landing", path: "/" });
});

test("a bookmark of an old hash page opens that page under /app", () => {
  assert.deepEqual(resolve("/", "#/"), { redirect: "/app/topology" }); // #/ was the topology page
  assert.deepEqual(resolve("/", "#/training"), { redirect: "/app/training" });
  assert.deepEqual(resolve("/", "#/join-codes"), { redirect: "/app/join-codes" });
  assert.deepEqual(resolve("/", "#/something-else"), { kind: "landing", path: "/" });
});

test("after signing in the browser only goes on to a dashboard page, never another site", () => {
  assert.equal(safeNext("/app/nodes"), "/app/nodes");
  assert.equal(safeNext("/app/nodes?x=1#y"), "/app/nodes");
  for (const bad of [null, undefined, "", "/", "/signin", "//evil.example/app", "https://evil.example/app",
    "/app/../signin", "/appx", "/app/nope", "javascript:alert(1)"]) {
    assert.equal(safeNext(bad), "/app", String(bad));
  }
});

test("a signed-out visit to a dashboard page goes to sign in, and comes back to that page", () => {
  assert.equal(signInFor("/app"), "/signin");
  assert.equal(signInFor("/app/join-codes"), "/signin?next=%2Fapp%2Fjoin-codes");
  assert.equal(safeNext(new URLSearchParams("next=%2Fapp%2Fjoin-codes").get("next")), "/app/join-codes");
});
