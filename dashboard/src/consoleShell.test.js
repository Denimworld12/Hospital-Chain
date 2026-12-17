// node --test: the organiser console's frame (components/ConsoleShell.jsx, shell.js), its not-found page
// (components/NotFound.jsx), and the router's fix for the blank page after a redirect (router.js useLocation).
// Components are rendered for real through Vite's SSR loader (the project's own JSX transform and aliases).

import { after, before, describe, test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

// Swaps router.js's "react" import for stand-in hooks the useLocation test drives (globalThis.__routerHooks).
const TEST_HOOKS = "virtual:router-test-hooks";
const testHooks = {
  name: "router-test-hooks",
  enforce: "pre",
  resolveId: (id) => (id === TEST_HOOKS ? id : null),
  load(id) {
    if (id !== TEST_HOOKS) return null;
    return [
      "export const createElement = () => null;",
      "export const useState = (v) => globalThis.__routerHooks.state(v);",
      "export const useEffect = (fn, deps) => globalThis.__routerHooks.effect(fn, deps);",
    ].join("\n");
  },
  transform(code, id) {
    if (!id.endsWith("/src/router.js?hooks")) return null;
    return code.replace(/from\s*(["'])react\1/, `from "${TEST_HOOKS}"`);
  },
};

let server;
let shell;
let chip;
let notFound;
let pages;
let router;

before(async () => {
  server = await createServer({
    configFile: new URL("../vite.config.js", import.meta.url).pathname,
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
    plugins: [testHooks],
  });
  shell = await server.ssrLoadModule("/src/components/ConsoleShell.jsx");
  chip = await server.ssrLoadModule("/src/shell.js");
  notFound = await server.ssrLoadModule("/src/components/NotFound.jsx");
  pages = {
    models: (await server.ssrLoadModule("/src/pages/Models.jsx")).default,
    settings: (await server.ssrLoadModule("/src/pages/Settings.jsx")).default,
  };
  router = await server.ssrLoadModule("/src/router.js?hooks");
});

after(() => server?.close());

const html = (type, props = {}) => renderToStaticMarkup(createElement(type, props));
const text = (markup) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ").trim();
// the <a> tags in markup, as { href, current, tab, text }
const links = (markup) => [...markup.matchAll(/<a([^>]*)>(.*?)<\/a>/g)].map(([, attrs, inner]) => ({
  href: attrs.match(/href="([^"]*)"/)?.[1],
  current: attrs.match(/aria-current="([^"]*)"/)?.[1],
  tab: attrs.match(/data-tab="([^"]*)"/)?.[1],
  text: text(inner),
}));
const section = (markup, testId) => {
  const m = markup.match(new RegExp(`<nav[^>]*data-testid="${testId}"[^>]*>(.*?)</nav>`));
  assert.ok(m, testId);
  return m[1];
};

const header = (route, props = {}) => html(shell.ConsoleHeader, {
  route, snapshot: { nodes: [], run: null }, connection: "live", username: "arao", onLogout() {}, ...props,
});

describe("the console header", () => {
  test("shows the five tabs, in order, each linking to its tab's home", () => {
    const tabs = links(section(header("/app/network"), "console-tabs"));
    assert.deepEqual(tabs.map((t) => [t.text, t.href]), [
      ["Network", "/app/network"], ["Runs", "/app/runs"], ["Models", "/app/models"], ["Security", "/app/security"],
      ["Settings", "/app/settings"],
    ]);
  });

  test("marks the tab of the page shown as current, on its home and on its other pages", () => {
    const current = (route) => links(section(header(route), "console-tabs")).filter((t) => t.current);
    assert.deepEqual(current("/app/network"), [{ href: "/app/network", current: "page", tab: "network", text: "Network" }]);
    assert.deepEqual(current("/app/network/nodes").map((t) => [t.tab, t.current]), [["network", "true"]]);
    assert.deepEqual(current("/app/runs/communication").map((t) => [t.tab, t.current]), [["runs", "true"]]);
    assert.deepEqual(current("/app/security").map((t) => [t.tab, t.current]), [["security", "page"]]);
    assert.deepEqual(current("/app/settings").map((t) => [t.tab, t.current]), [["settings", "page"]]);
    // a page that is not there: no tab is current
    assert.deepEqual(current("/app/nope"), []);
    // and the class follows the same tab
    assert.equal([...header("/app/models/assessment").matchAll(/console-tabs__item--active/g)].length, 1);
  });

  test("carries the run chip, linking to Runs, and who is signed in with the way out", () => {
    const out = header("/app/security");
    assert.match(out, /data-testid="run-chip"[^>]*>/);
    assert.ok(links(out).some((l) => l.href === "/app/runs" && /No run/.test(l.text)));
    assert.match(text(out), /arao/);
    assert.match(out, /<button[^>]*>Sign out<\/button>/);
  });

  test("says when the data is not live, beside the run chip", () => {
    const out = header("/app/network", { connection: "reconnecting" });
    assert.match(out, /data-testid="connection-note"/);
    assert.match(text(out), /Reconnecting/);
    assert.doesNotMatch(header("/app/network"), /connection-note/);
  });
});

describe("the run chip", () => {
  const nodes = [{ node_id: "a", status: "alive", current_round: 186 }, { node_id: "b", status: "alive", current_round: 185 },
    { node_id: "c", status: "down", current_round: 300 }];
  const snap = (run) => ({ nodes, run });

  test("says what the run is doing, in words, with a tone that repeats it", () => {
    assert.deepEqual(chip.runChip(snap(null)), { tone: "idle", label: "No run" });
    assert.deepEqual(chip.runChip(snap({ run_id: "run-13", state: "running", total_rounds: 400 })),
      { tone: "active", label: "run-13 · round 186 of 400" });
    assert.deepEqual(chip.runChip(snap({ run_id: "run-13", state: "paused", total_rounds: 400 })),
      { tone: "waiting", label: "run-13 · paused at round 186" });
    assert.deepEqual(chip.runChip(snap({ run_id: "run-13", state: "completed" })), { tone: "ok", label: "run-13 · completed" });
    assert.deepEqual(chip.runChip(snap({ run_id: "run-13", state: "ended_without_consensus" })),
      { tone: "attention", label: "run-13 · ended without agreement" });
    assert.deepEqual(chip.runChip(snap({ run_id: "run-13", state: "stopped" })), { tone: "idle", label: "run-13 · stopped" });
  });

  test("before the first snapshot, says it is connecting rather than showing a made-up state", () => {
    assert.deepEqual(chip.runChip(null, "connecting"), { tone: "waiting", label: "Connecting to your hub" });
    assert.equal(chip.connectionNote("live"), null);
    assert.equal(chip.connectionNote("reconnecting"), "Reconnecting");
    // no snapshot yet: the chip already says it, so no second note
    assert.doesNotMatch(html(shell.RunChip, { snapshot: null, connection: "connecting" }), /connection-note/);
  });
});

describe("the phone's bottom bar", () => {
  const bar = (route) => links(section(html(shell.BottomBar, { route }), "bottom-bar"));

  test("has the same five tabs, each a drawing over its name", () => {
    const out = html(shell.BottomBar, { route: "/app/network" });
    assert.deepEqual(bar("/app/network").map((t) => [t.text, t.href]), [
      ["Network", "/app/network"], ["Runs", "/app/runs"], ["Models", "/app/models"], ["Security", "/app/security"],
      ["Settings", "/app/settings"],
    ]);
    // a drawing per tab, hidden from screen readers (the name says it)
    assert.equal([...out.matchAll(/<svg[^>]*aria-hidden="true"/g)].length, 5);
    assert.match(out, /aria-label="Console sections \(phone\)"/);
  });

  test("marks the current tab like the header does", () => {
    assert.deepEqual(bar("/app/runs").filter((t) => t.current).map((t) => [t.tab, t.current]), [["runs", "page"]]);
    assert.deepEqual(bar("/app/network/topology").filter((t) => t.current).map((t) => [t.tab, t.current]),
      [["network", "true"]]);
    assert.deepEqual(bar("/app/nope").filter((t) => t.current), []);
  });

  test("is styled away above phone width, and the header's tabs below it", async () => {
    const { readFile } = await import("node:fs/promises");
    const css = await readFile(new URL("./styles.css", import.meta.url), "utf8");
    assert.match(css, /\.console-bottom-bar \{\s*display: none;/);
    const phone = css.slice(css.indexOf("@media (max-width: 640px) {\n  .console-header__inner"));
    assert.match(phone, /\.console-tabs,\s*\.console-header \.console-header__logout \{\s*display: none;/);
    assert.match(phone, /\.console-bottom-bar \{[^}]*position: fixed;[^}]*display: grid;/);
  });
});

describe("a tab's pages", () => {
  test("show under the header for a tab of more than one page, the current one marked", () => {
    const sub = links(section(html(shell.TabPages, { route: "/app/network/nodes" }), "tab-pages"));
    assert.deepEqual(sub.map((l) => [l.text, l.href, l.current]), [
      ["Overview", "/app/network", undefined], ["Topology", "/app/network/topology", undefined],
      ["Nodes", "/app/network/nodes", "page"], ["Join codes", "/app/network/join-codes", undefined],
    ]);
    assert.equal(html(shell.TabPages, { route: "/app/security" }), "");
    assert.equal(html(shell.TabPages, { route: "/app/nope" }), "");
  });
});

describe("the not-found page", () => {
  test("in the console: says the page doesn't exist, shows the address, and leads back to Network", () => {
    const out = html(notFound.NotFound, { path: "/app/invite", to: "/app/network", label: "Go to Network" });
    assert.match(out, /<h1[^>]*>This page doesn&#x27;t exist<\/h1>/);
    assert.match(text(out), /\/app\/invite/);
    assert.deepEqual(links(out), [{ href: "/app/network", current: undefined, tab: undefined, text: "Go to Network" }]);
  });

  test("on the demo: leads back into the demo; elsewhere: to the landing page", () => {
    const demo = html(notFound.default, { path: "/demo/does-not-exist" });
    assert.match(demo, /data-testid="not-found-page"/);
    assert.ok(links(demo).some((l) => l.href === "/demo" && l.text === "Back to the demo"));
    const site = html(notFound.default, { path: "/nope" });
    assert.ok(links(site).some((l) => l.href === "/" && l.text === "Go to the home page"));
    assert.match(text(site), /\/nope/);
  });
});

describe("the new tabs' pages", () => {
  test("Models says where things stand, with no made-up model", () => {
    const t = text(html(pages.models));
    assert.match(t, /Choosing a model arrives in a later update/);
    assert.match(t, /the model it was set up with/);
  });

  test("Settings shows who is signed in and the way out", () => {
    const out = html(pages.settings, { username: "arao", onLogout() {} });
    assert.match(out, /data-testid="settings-username">arao</);
    assert.match(out, /Sign out/);
  });
});

describe("the router after a redirect", () => {
  // A redirect (a child's effect) can navigate before useLocation (the parent's effect) listens: the page then
  // stayed blank. useLocation must read the location again once it listens.
  test("useLocation picks up a navigation that happened before it subscribed", () => {
    const listeners = {};
    const fakeWindow = {
      location: { pathname: "/demo/does-not-exist", search: "", hash: "" },
      history: {
        replaceState(_s, _t, to) { fakeWindow.location = { pathname: to, search: "", hash: "" }; },
        pushState(_s, _t, to) { fakeWindow.location = { pathname: to, search: "", hash: "" }; },
      },
      addEventListener: (type, fn) => { listeners[type] = fn; },
      removeEventListener: (type) => { delete listeners[type]; },
      dispatchEvent: (ev) => listeners[ev.type]?.(),
      scrollTo() {},
    };
    const saved = globalThis.window;
    globalThis.window = fakeWindow;
    let state;
    let effect;
    globalThis.__routerHooks = {
      state: (init) => {
        state = typeof init === "function" ? init() : init;
        return [state, (next) => { state = typeof next === "function" ? next(state) : next; }];
      },
      effect: (fn) => { effect = fn; },
    };
    try {
      const first = router.useLocation();
      assert.equal(first.pathname, "/demo/does-not-exist");
      // the child's redirect runs first: nobody is listening yet
      router.navigate("/demo", { replace: true });
      assert.equal(state.pathname, "/demo/does-not-exist");
      // then the parent's effect subscribes, and must catch up
      const cleanup = effect();
      assert.equal(state.pathname, "/demo");
      // later navigations still arrive, and an unchanged location keeps the same object (no extra render)
      const before = state;
      listeners.popstate();
      assert.equal(state, before);
      router.navigate("/demo/nodes");
      assert.equal(state.pathname, "/demo/nodes");
      cleanup();
      assert.deepEqual(Object.keys(listeners), []);
    } finally {
      globalThis.window = saved;
      delete globalThis.__routerHooks;
    }
  });
});
