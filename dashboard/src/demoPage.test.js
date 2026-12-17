// node --test: /demo on a hub that runs a real network (#67). Only a demo hub (server/demo-hub.js) streams the
// recorded run; on any other hub the page must not claim to be a recording, show demo pages that stay empty, or
// leave the visitor without a way to the hosted public demo. App.jsx is rendered for real through Vite's SSR loader
// with its snapshot hook swapped for one that reports the connection under test.

import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const STUB = "virtual:use-snapshot-stub";
const stubSnapshot = {
  name: "stub-use-snapshot",
  enforce: "pre",
  resolveId: (id) => (id === STUB ? id : null),
  load: (id) => (id === STUB
    ? "export function useSnapshot() { return { snapshot: null, connection: globalThis.__demoConnection }; }"
    : null),
  transform(code, id) {
    if (!id.endsWith("/src/App.jsx")) return null;
    return code.replace(/from\s*(["'])\.\/useSnapshot\.js\1/, `from "${STUB}"`);
  },
};

let server;
let App;
let DemoBanner;
let PUBLIC_DEMO_URL;

before(async () => {
  server = await createServer({
    configFile: new URL("../vite.config.js", import.meta.url).pathname,
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
    plugins: [stubSnapshot],
  });
  App = (await server.ssrLoadModule("/src/App.jsx")).default;
  DemoBanner = (await server.ssrLoadModule("/src/components/DemoBanner.jsx")).default;
  ({ PUBLIC_DEMO_URL } = await server.ssrLoadModule("/src/landing.js"));
});

after(() => server?.close());

const text = (html) => html.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ");

function renderDemo(connection) {
  globalThis.__demoConnection = connection;
  try {
    return renderToStaticMarkup(createElement(App, { route: "/demo", demo: true }));
  } finally {
    delete globalThis.__demoConnection;
  }
}

test("on a hub that runs a real network, /demo says so and links to the hosted public demo", () => {
  const html = renderDemo("unavailable");
  const t = text(html);
  assert.match(t, /This is a MedChain network's own hub, not the demo\./);
  assert.match(html, new RegExp(`<a href="${PUBLIC_DEMO_URL}"[^>]*>${PUBLIC_DEMO_URL}</a>`));
  // nothing that is false here: no recording, no "no hospital is contacted", no demo pages that stay empty
  assert.doesNotMatch(t, /recorded|nothing is live|no hospital is contacted|Demo:/i);
  assert.doesNotMatch(html, /aria-label="Demo pages"/);
  assert.doesNotMatch(t, /unavailable/i);
});

test("on a demo hub, /demo is still the recorded run with its pages", () => {
  const html = renderDemo("connecting");
  const t = text(html);
  assert.match(t, /Demo: recorded, nothing is live\./);
  assert.match(html, /aria-label="Demo pages"/);
  assert.match(t, /no hospital is contacted/);
  assert.doesNotMatch(html, /data-testid="public-demo-link"/);
});

test("the banner on its own: only the real-hub state points away to the public demo", () => {
  for (const connection of ["connecting", "busy", "reconnecting", "unsupported", "live"]) {
    const html = renderToStaticMarkup(createElement(DemoBanner, { connection, loop: null }));
    assert.doesNotMatch(html, /public-demo-link/, connection);
  }
  const real = renderToStaticMarkup(createElement(DemoBanner, { connection: "unavailable", loop: null }));
  assert.match(real, /data-testid="public-demo-link"/);
});
