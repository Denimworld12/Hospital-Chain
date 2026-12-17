// node --test: the public guide pages (pages/HowItWorks.jsx, pages/JoinGuide.jsx and their frame) are static.
// They read their source, since a public page must never reach the hub's data or take a join code: no session,
// no /api call, no WebSocket, no form. The join code goes only into the installer on the hospital's computer.

import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const read = (rel) => fs.readFileSync(new URL(rel, import.meta.url), "utf8");
const PAGES = {
  "pages/HowItWorks.jsx": read("./pages/HowItWorks.jsx"),
  "pages/JoinGuide.jsx": read("./pages/JoinGuide.jsx"),
  "components/PublicPage.jsx": read("./components/PublicPage.jsx"),
};

test("a public guide page calls no API, opens no WebSocket and asks for no session", () => {
  for (const [name, src] of Object.entries(PAGES)) {
    for (const banned of ["fetch(", "/api", "WebSocket", "/ws", "useAuth", "useSnapshot", "auth.js", "useSnapshot.js"]) {
      assert.ok(!src.includes(banned), `${name} uses ${banned}`);
    }
  }
});

test("a public guide page has no form or input, so it can never take a join code", () => {
  for (const [name, src] of Object.entries(PAGES)) {
    for (const banned of ["<form", "<input", "<textarea", "onSubmit", "useState"]) {
      assert.ok(!src.includes(banned), `${name} has ${banned}`);
    }
  }
});

test("the join guide says the code goes only into the installer, never into a web page", () => {
  const src = PAGES["pages/JoinGuide.jsx"];
  assert.match(src, /only into the installer on your own computer/);
  assert.match(src, /never asks for\s+it/);
  // the four steps of the quick start, in order
  const titles = [...src.matchAll(/guide__step-title">([^<]+)</g)].map((m) => m[1]);
  assert.deepEqual(titles.slice(0, 4), ["Get invited", "Install Docker and Tailscale", "Run the installer", "You&apos;re in"]);
});

test("How it works shows both figures from docs/figures", () => {
  const src = PAGES["pages/HowItWorks.jsx"];
  assert.match(src, /@figures\/system-architecture\.svg/);
  assert.match(src, /@figures\/qgadmm-round-flow\.svg/);
  for (const f of ["system-architecture.svg", "qgadmm-round-flow.svg"]) {
    assert.ok(fs.existsSync(new URL(`../../docs/figures/${f}`, import.meta.url)), f);
  }
});
