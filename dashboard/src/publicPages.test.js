// node --test: the public pages (/, /how-it-works, /join) are static. They are rendered for real through Vite's SSR
// loader (the project's own JSX transform and aliases), with the network APIs trapped, because a public page must
// never reach the hub's data or take a join code: no session, no API call, no WebSocket, no form. The join code
// goes only into the installer on the hospital's computer.
//
// A server render never runs effects, and an effect is where a React page would normally fetch. So for these
// renders the app's "react" import is swapped for one whose useEffect, useLayoutEffect and useInsertionEffect run
// their callback at once: a page that fetches or opens a socket in an effect calls the trap and fails.

import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

// Vite's SSR loader hands a bare "react" straight to Node (no plugin resolves it), so the swap rewrites the import
// itself in the app's own modules; the swapped module's own "react" import is the real one.
const RUN_EFFECTS = "virtual:react-run-effects";
// a page that fetches in an effect, the normal React way: proof that the swap really runs effects
const LEAKY = "/src/__test-leaky-page.jsx";
const runEffects = {
  name: "test-run-effects",
  enforce: "pre",
  resolveId(id) {
    if (id === LEAKY || id === RUN_EFFECTS) return id;
    return null;
  },
  load(id) {
    if (id === LEAKY) {
      return 'import { createElement, useEffect } from "react";\n'
        + 'export default function Leaky() { useEffect(() => { fetch("/api/snapshot"); }, []); '
        + 'return createElement("p", null, "hi"); }';
    }
    if (id !== RUN_EFFECTS) return null;
    return [
      'import * as React from "react";',
      'export * from "react";',
      "export default React;",
      "const run = (effect) => { effect(); };",
      "export const useEffect = run;",
      "export const useLayoutEffect = run;",
      "export const useInsertionEffect = run;",
    ].join("\n");
  },
  transform(code, id) {
    if (id === RUN_EFFECTS || !(id === LEAKY || id.includes("/dashboard/src/"))) return null;
    return code.replace(/(from\s*|import\s*)(["'])react\2/g, `$1$2${RUN_EFFECTS}$2`);
  },
};

const NETWORK = ["fetch", "WebSocket", "EventSource", "XMLHttpRequest"];

let server;
let resolve;
let GUIDE_PAGES;
let PUBLIC_VIEWS;
let pages;

before(async () => {
  server = await createServer({
    configFile: new URL("../vite.config.js", import.meta.url).pathname,
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
    plugins: [runEffects],
  });
  ({ resolve, GUIDE_PAGES } = await server.ssrLoadModule("/src/routes.js"));
  ({ PUBLIC_VIEWS } = await server.ssrLoadModule("/src/publicViews.js"));
  pages = Object.fromEntries(await Promise.all(
    [["howItWorks", "/src/pages/HowItWorks.jsx"], ["join", "/src/pages/JoinGuide.jsx"]].map(
      async ([key, mod]) => [key, (await server.ssrLoadModule(mod)).default],
    ),
  ));
});

after(() => server?.close());

// the one request a public page may make: the join guide asking its own hub whether it has native downloads
const INSTALL_INFO = "/api/install-info";

// Renders a component with every network API trapped; returns the markup, the APIs it reached for, and the
// allowed install-info GETs it made (answered with a request that never finishes, as an unreachable hub would).
function render(Component, props = {}) {
  const calls = [];
  const asked = [];
  const saved = Object.fromEntries(NETWORK.map((k) => [k, globalThis[k]]));
  for (const k of NETWORK) {
    globalThis[k] = function trapped(url, init) {
      if (k === "fetch" && url === INSTALL_INFO && init === undefined) {
        asked.push(url);
        return new Promise(() => {});
      }
      calls.push(k);
      throw new Error(`${k} called by a public page`);
    };
  }
  try {
    return { html: renderToStaticMarkup(createElement(Component, props)), calls, asked };
  } catch (err) {
    return { html: "", calls, asked, err };
  } finally {
    Object.assign(globalThis, saved);
  }
}

const text = (html) => html.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, " ");

test("the trap works: a page that fetches in an effect is caught", async () => {
  const Leaky = (await server.ssrLoadModule(LEAKY)).default;
  assert.deepEqual(render(Leaky).calls, ["fetch"]);
});

test("every public path renders its public page through the route table, never the sign-in gate", () => {
  for (const [path, testId] of [["/", "landing"], ["/how-it-works", "how-it-works"], ["/join", "join-guide"]]) {
    const { kind } = resolve(path);
    const View = PUBLIC_VIEWS[kind];
    assert.ok(View, `${path} (${kind}) has a public view`);
    const { html, calls, err } = render(View);
    assert.ifError(err);
    assert.deepEqual(calls, [], path);
    assert.match(html, new RegExp(`data-testid="${testId}"`), path);
  }
  for (const g of GUIDE_PAGES) assert.ok(PUBLIC_VIEWS[g.kind], g.path);
  assert.equal(PUBLIC_VIEWS["how-it-works"], pages.howItWorks);
  assert.equal(PUBLIC_VIEWS.join, pages.join);
  for (const kind of ["signin", "app"]) assert.equal(PUBLIC_VIEWS[kind], undefined, kind);
});

test("an unknown public or demo path renders the not-found page, with no network call and no form", () => {
  for (const path of ["/nope", "/demo/does-not-exist"]) {
    const route = resolve(path);
    assert.equal(route.kind, "not-found", path);
    const View = PUBLIC_VIEWS[route.kind];
    const { html, calls, err } = render(() => createElement(View, { path: route.path }));
    assert.ifError(err);
    assert.deepEqual(calls, [], path);
    assert.match(html, /data-testid="not-found-page"/, path);
    assert.match(html, /This page doesn&#x27;t exist/, path);
    assert.doesNotMatch(html, /<(form|input|textarea|select)[\s>]/i, path);
  }
});

test("a public guide page makes no network call, even from its effects, except the join guide's one question to its hub", () => {
  for (const [name, Page] of Object.entries(pages)) {
    const { html, calls, asked, err } = render(Page);
    assert.ifError(err);
    assert.deepEqual(calls, [], name);
    assert.deepEqual(asked, name === "join" ? [INSTALL_INFO] : [], name);
    assert.ok(html.length > 500, `${name} rendered`);
  }
});

test("a public guide page has no form, input, textarea or select, so it can never take a join code", () => {
  for (const [name, Page] of Object.entries(pages)) {
    assert.doesNotMatch(render(Page).html, /<(form|input|textarea|select)[\s>]/i, name);
  }
});

test("each guide page has one h1, its title", () => {
  for (const [name, Page] of Object.entries(pages)) {
    assert.equal([...render(Page).html.matchAll(/<h1[\s>]/g)].length, 1, name);
  }
});

test("the join guide says the code goes only into the installer, never into a web page", () => {
  const t = text(render(pages.join).html);
  assert.match(t, /only into the installer on your own computer/);
  assert.match(t, /never asks for it/);
});

test("the join guide lists the four steps in order", () => {
  const titles = [...render(pages.join).html.matchAll(/guide__step-title">([^<]+)</g)].map((m) => text(m[1]));
  assert.deepEqual(titles.slice(0, 4), ["Get invited", "Install Tailscale", "Run the installer", "You're in"]);
});

test("the join guide leads with Docker while the hub has not said it has native downloads, and keeps native underneath", () => {
  const html = render(pages.join).html;
  const systems = [...html.matchAll(/data-testid="join-os"><b>([^<]+)<\/b>/g)].map((m) => m[1]);
  assert.deepEqual(systems, ["macOS:", "Linux:", "Windows:"]);
  const t = text(html);
  assert.match(t, /ends with install\.sh \| MEDCHAIN_HUB=… bash/);
  assert.match(t, /ends with install\.ps1 \| iex/);
  assert.match(t, /Docker Desktop/);
  assert.match(t, /download of about 2 GB/);
  assert.doesNotMatch(t, /That is all/);
  const native = text(html.match(/data-testid="join-native">([\s\S]*?)<\/p>/)[1]);
  assert.match(native, /If your organiser's release has native downloads/);
  assert.match(native, /no Docker and no Python \(a download of 250 to 400 MB depending on your system\)/);
  assert.match(native, /not code-signed yet/);
  assert.match(native, /More info ?, then Run anyway/);
  assert.match(native, /Firewall may ask/);
  assert.ok(html.indexOf('data-testid="join-os"') < html.indexOf('data-testid="join-native"'), "Docker steps come first");
});

test("the join guide, once the hub says it has native downloads, leads with the native steps and keeps Docker underneath", async () => {
  const { JoinGuideView } = await server.ssrLoadModule("/src/pages/JoinGuide.jsx");
  const html = render(JoinGuideView, { native: true }).html;
  const t = text(html);
  assert.match(t, /ends with install-native\.sh \| MEDCHAIN_HUB=… bash/);
  assert.match(t, /ends with install-native\.ps1 \| iex/);
  assert.match(t, /You need no Docker and no Python/);
  assert.match(t, /download of 250 to 400 MB depending on your system/);
  assert.match(t, /not code-signed yet/);
  assert.match(t, /More info ?, then Run anyway/);
  assert.match(t, /needs an administrator's password/);
  assert.doesNotMatch(t, /download of about 2 GB/);
  const docker = text(html.match(/data-testid="join-docker">([\s\S]*?)<\/p>/)[1]);
  assert.match(docker, /use Docker instead/);
  assert.ok(html.indexOf('data-testid="join-os"') < html.indexOf('data-testid="join-docker"'), "native steps come first");
  const off = text(render(JoinGuideView, { native: false }).html);
  assert.match(off, /ends with install\.sh/);
  assert.doesNotMatch(off, /You need no Docker and no Python/);
});

test("the Join codes page leads with Docker until the hub says its release carries native downloads", async () => {
  const { InstallCommands } = await server.ssrLoadModule("/src/pages/JoinCodes.jsx");
  const show = (native) => renderToStaticMarkup(createElement(InstallCommands, { install: { hub: "100.1.1.1:8100", version: "v1.2.0", native } }));
  const off = show(false);
  assert.match(off, /data-testid="install-docker-macos"/);
  assert.match(off, /<details data-testid="native-later"><summary>Available once your hub&#x27;s release includes native downloads/);
  assert.ok(off.indexOf("install-docker-macos") < off.indexOf("install-native.sh"), "Docker is the primary command");
  const on = show(true);
  assert.ok(on.indexOf("install-native.sh") < on.indexOf("install-docker-macos"), "native is the primary command");
  assert.doesNotMatch(on, /native-later/);
});

test("the Join codes page offers no copy button for a command it could not fill in, and says how to fix it (#71)", async () => {
  const { InstallCommands } = await server.ssrLoadModule("/src/pages/JoinCodes.jsx");
  const show = (hub) => renderToStaticMarkup(createElement(InstallCommands, { install: { hub, version: "v1.2.0", native: false } }));
  const unknown = show(null);
  assert.doesNotMatch(unknown, /data-testid="copy-/);
  assert.match(text(unknown), /Set HUB_ADDRESS in kits\/directory\/hub\.env to this laptop's tailscale ip -4 ?, then restart the dashboard: run make hub again/);
  const known = show("100.1.1.1:8100");
  assert.match(known, /data-testid="copy-install-docker-macos"/);
  assert.doesNotMatch(known, /hub-address-unknown/);
  // the Docker command under "macOS or Linux" says so on its button too
  assert.match(known, /data-testid="copy-install-docker-macos"[^>]*>Copy the macOS \/ Linux command</);
});

test("both pages say what really leaves a hospital, and the limits of the privacy claim", () => {
  for (const [name, Page] of Object.entries(pages)) {
    const t = text(render(Page).html);
    // the model itself, and the proof's details, leave too (node/main.py GET /model, node/proof.py)
    assert.match(t, /trained model's weights only after every hospital on the run has finished at consensus/, name);
    assert.match(t, /made to stop early/, name);
    assert.match(t, /During a run, your model's round, residual and its score on your held-out patients: numbers, never its weights/, name);
    assert.match(t, /Tailscale name, round-trip times/, name);
    // the README's privacy limits, and the research release's data source (the hub hands out the slices)
    assert.match(t, /no differential privacy and no secure aggregation/, name);
    assert.match(t, /not as a formal privacy guarantee/, name);
    assert.match(t, /slice of the public UCI heart-disease data/, name);
    // claims stronger than the code supports
    for (const over of [/patient rows never leave/i, /can't do See patient data/i, /holds no patient data/i,
      /your patients stay/i, /Forge a hospital's update/i, /key only that hospital holds/i]) {
      assert.doesNotMatch(t, over, `${name}: ${over}`);
    }
  }
});

test("the public pages agree on what the organiser's hub can see: never a hospital's model mid-run (#64)", () => {
  const how = text(render(pages.howItWorks).html);
  assert.doesNotMatch(how, /read each node's model/);
  assert.match(how, /read each hospital's training numbers during a run, the agreed model once every hospital has finished at consensus/);
  for (const [name, Page] of Object.entries(pages)) {
    // every documented hospital path runs with TLS and no network-wide secret
    assert.doesNotMatch(text(render(Page).html), /shared secret/i, name);
  }
});

test("the join guide's rejoin step is one an installer's hospital can run (#64)", () => {
  const t = text(render(pages.join).html);
  assert.doesNotMatch(t, /\(python -m node\.leave --rejoin\)/, "no bare Python command: an installer's hospital has no Python");
  assert.match(t, /docker compose \.\.\. run --rm node python -m node\.leave --rejoin/);
  assert.match(t, /Leave command the installer printed with --rejoin added/);
});

test("How it works is honest about the organiser's single signing key", () => {
  const t = text(render(pages.howItWorks).html);
  assert.match(t, /tamper-evident log \(not a blockchain\)/);
  assert.match(t, /one directory key, the organiser's, signs that log alone/);
  assert.match(t, /What the organiser can do/);
});

test("How it works shows both figures", () => {
  const imgs = [...render(pages.howItWorks).html.matchAll(/<img[^>]*src="([^"]+)"/g)].map((m) => m[1]);
  for (const f of ["system-architecture.svg", "qgadmm-round-flow.svg"]) {
    assert.ok(imgs.some((s) => s.includes(f)), f);
  }
});
