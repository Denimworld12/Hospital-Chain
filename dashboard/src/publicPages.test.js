// node --test: the public guide pages (/how-it-works, /join) are static. They are rendered for real through
// Vite's SSR loader (the project's own JSX transform and aliases), with the network APIs trapped, because a public
// page must never reach the hub's data or take a join code: no session, no API call, no WebSocket, no form.
// The join code goes only into the installer on the hospital's computer.

import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
const render = {};

before(async () => {
  server = await createServer({
    configFile: new URL("../vite.config.js", import.meta.url).pathname,
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  const calls = [];
  const trap = (name) => () => { calls.push(name); throw new Error(`${name} called by a public page`); };
  const saved = { fetch: globalThis.fetch, WebSocket: globalThis.WebSocket };
  for (const [key, mod] of [["howItWorks", "/src/pages/HowItWorks.jsx"], ["join", "/src/pages/JoinGuide.jsx"]]) {
    const Page = (await server.ssrLoadModule(mod)).default;
    globalThis.fetch = trap("fetch");
    globalThis.WebSocket = trap("WebSocket");
    try {
      render[key] = renderToStaticMarkup(createElement(Page));
    } finally {
      Object.assign(globalThis, saved);
    }
  }
  render.calls = calls;
});

after(() => server?.close());

const PAGES = ["howItWorks", "join"];

test("a public guide page renders without calling fetch or opening a WebSocket", () => {
  assert.deepEqual(render.calls, []);
  for (const p of PAGES) assert.ok(render[p].length > 500, `${p} rendered`);
});

test("a public guide page has no form, input, textarea or select, so it can never take a join code", () => {
  for (const p of PAGES) {
    assert.doesNotMatch(render[p], /<(form|input|textarea|select)[\s>]/i, p);
  }
});

test("the join guide says the code goes only into the installer, never into a web page", () => {
  const text = render.join.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
  assert.match(text, /only into the installer on your own computer/);
  assert.match(text, /never asks for it/);
});

test("the join guide lists the four quick-start steps in order", () => {
  const titles = [...render.join.matchAll(/guide__step-title">([^<]+)</g)].map((m) => m[1]);
  assert.deepEqual(titles.slice(0, 4), ["Get invited", "Install Docker and Tailscale", "Run the installer", "You&#x27;re in"]);
});

test("How it works shows both figures", () => {
  const imgs = [...render.howItWorks.matchAll(/<img[^>]*src="([^"]+)"/g)].map((m) => m[1]);
  for (const f of ["system-architecture.svg", "qgadmm-round-flow.svg"]) {
    assert.ok(imgs.some((s) => s.includes(f)), f);
  }
});
