// node --test: the organiser console's small promises (#71), rendered for real through Vite's SSR loader: no
// "Round 0 / 20" before any run, a sign-in page that says how to restart the dashboard, and one word ("invite")
// for what the organiser creates, keeping "join code" for what the hospital types.

import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let pages;

before(async () => {
  server = await createServer({
    configFile: new URL("../vite.config.js", import.meta.url).pathname,
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  const load = async (m) => (await server.ssrLoadModule(m)).default;
  pages = {
    training: await load("/src/pages/TrainingMonitor.jsx"),
    login: await load("/src/pages/Login.jsx"),
    joinCodes: await load("/src/pages/JoinCodes.jsx"),
  };
});

after(() => server?.close());

const text = (html) => html.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ");
const node = { node_id: "hospital-a", display_name: "Hospital A", patients: 101, status: "up", last_heartbeat: 1 };

test("before any run, a hospital's card says there is no run, never a made-up round limit", () => {
  const t = text(renderToStaticMarkup(createElement(pages.training, { snapshot: { nodes: [node], run: null, metrics: {} } })));
  assert.match(t, /No run yet/);
  assert.doesNotMatch(t, /Round 0 \/ 20/);
  const running = { nodes: [node], run: { run_id: "r-1", state: "running", total_rounds: 400 },
    metrics: { "hospital-a": [{ round: 7, loss: 0.5, accuracy: 0.8 }] } };
  assert.match(text(renderToStaticMarkup(createElement(pages.training, { snapshot: running }))), /Round 7 \/ 400/);
});

test("with no admin account yet, the sign-in page gives the command that restarts the dashboard on each path", () => {
  const t = text(renderToStaticMarkup(createElement(pages.login, { mode: "no-account", onLogin() {} })));
  assert.match(t, /MEDCHAIN_ADMIN_PASSWORD=\.\.\. make up/);
  assert.match(t, /kits\/directory\/hub\.env , then run make hub/);
});

test("the organiser's page for creating one is about invites; the hospital still types a join code", () => {
  const html = renderToStaticMarkup(createElement(pages.joinCodes));
  const t = text(html);
  assert.match(html, /<h[12][^>]*>Invites<\/h[12]>/);
  assert.match(t, /Create an invite/);
  assert.doesNotMatch(t, /Create a join code|Join codes/);
  assert.match(t, /one join code, one hospital/);
});
