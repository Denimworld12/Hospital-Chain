// node --test: the public demo as a stranger meets it. The pages are rendered for real through Vite's SSR loader (the
// project's own JSX transform and aliases), read-only as /demo renders them, from the shipped recording's frames as
// the demo hub plays them (server/demo.js). Covers:
// - the finished run's model card says the hospitals agreed (issue 59);
// - on the demo hub, no Sign in, and /signin and /app say it is the public demo (issue 60);
// - the demo speaks plainly: no head/tail, membership epoch, primal residual, epsilon or b=2 (issue 61);
// - on a phone: a bottom bar, the chain as rows, no drawing under a title, the audit log as stacked rows (issue 62);
// - a visible focus ring, legend words in ink, and a skip link to <main> (issue 63).

import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import { DemoLoop } from "../server/demo.js";

const RECORDING = JSON.parse(fs.readFileSync(new URL("../server/demo-recording.json", import.meta.url), "utf8"));
const loop = new DemoLoop(RECORDING, { holdS: 12 });
const END = loop.snapshotAt(loop.duration * 1000);
const MID = loop.snapshotAt(30000);

const read = (rel) => fs.readFileSync(new URL(rel, import.meta.url), "utf8");

let server;
const mods = {};

before(async () => {
  server = await createServer({
    configFile: new URL("../vite.config.js", import.meta.url).pathname,
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  const load = async (key, path) => (mods[key] = await server.ssrLoadModule(path));
  await Promise.all([
    load("caps", "/src/capabilities.js"),
    load("card", "/src/components/ConsensusModel.jsx"),
    load("consensus", "/src/components/Consensus.jsx"),
    load("topology", "/src/components/Topology.jsx"),
    load("training", "/src/pages/TrainingMonitor.jsx"),
    load("comm", "/src/pages/Communication.jsx"),
    load("audit", "/src/pages/AuditLog.jsx"),
    load("shell", "/src/components/DemoShell.jsx"),
    load("landing", "/src/pages/Landing.jsx"),
    load("publicPage", "/src/components/PublicPage.jsx"),
    load("notice", "/src/components/DemoHubNotice.jsx"),
    load("hub", "/src/hub.js"),
    load("copy", "/src/demoCopy.js"),
  ]);
});

after(() => server?.close());

// Markup of a component, read-only (as /demo renders it) unless readOnly is false.
const render = (mod, props = {}, { readOnly = true, name = "default" } = {}) => renderToStaticMarkup(
  createElement(mods.caps.Capabilities.Provider, { value: { readOnly } }, createElement(mods[mod][name], props)),
);
const text = (html) => html.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&")
  .replace(/\s+/g, " ");

// ---- 59: the finished run's model card -------------------------------------------------------------------------

test("59: at the end of the loop the demo's model card says the hospitals agreed, with the gap between them", () => {
  const out = text(render("card", { recorded: END.model }));
  assert.match(out, /Consensus at round 127/);
  assert.match(out, /between neighbouring hospitals: 3\.67e-4/);
  assert.match(out, /The hospitals agreed at round 127/);
  assert.doesNotMatch(out, /asks no hospital for its weights/);
  assert.doesNotMatch(out, /: - \./);
});

test("59: mid-run the demo's card shows no agreement yet, and still a numeric gap", () => {
  const out = text(render("card", { recorded: MID.model }));
  assert.doesNotMatch(out, /Consensus at round/);
  assert.match(out, /between neighbouring hospitals: \d\.\d\de-\d/);
});

// ---- 60: Sign in on the demo hub --------------------------------------------------------------------------------

test("60: on the demo hub the landing page offers no Sign in, and the organiser's card points to setting up a hub", () => {
  const demo = render("landing", { demoHub: true }, { readOnly: false });
  assert.doesNotMatch(demo, /href="\/signin"/);
  assert.match(demo, /data-action="own-hub"[^>]*>Set up a hub|href="https:\/\/github\.com\/Denimworld12\/Hospital-Chain#quick-start"/);
  assert.match(text(demo), /Run your own network/);
  // a real hub keeps its sign-in
  assert.match(render("landing", { demoHub: false }, { readOnly: false }), /href="\/signin"/);
});

test("60: on the demo hub a guide page's header has no Sign in", () => {
  assert.doesNotMatch(render("publicPage", { path: "/join", demoHub: true }, { readOnly: false }), /href="\/signin"/);
  assert.match(render("publicPage", { path: "/join", demoHub: false }, { readOnly: false }), /href="\/signin"/);
});

test("60: /signin and /app on the demo hub say it is the public demo, with the ways on, and no form", () => {
  const html = render("notice", { path: "/signin" }, { readOnly: false });
  assert.match(text(html), /This is MedChain's public demo/);
  assert.match(text(html), /no accounts and controls nothing/);
  assert.match(html, /href="\/demo"/);
  assert.match(html, /href="https:\/\/github\.com\/Denimworld12\/Hospital-Chain#quick-start"/);
  assert.doesNotMatch(html, /<(form|input)[\s>]/);
  assert.doesNotMatch(html, /href="\/signin"/);
});

test("60: the page knows it is on a demo hub from the mark on <html>, without a call", () => {
  const saved = globalThis.document;
  try {
    globalThis.document = { documentElement: { dataset: { hub: "demo" } } };
    assert.equal(mods.hub.isDemoHub(), true);
    globalThis.document = { documentElement: { dataset: {} } };
    assert.equal(mods.hub.isDemoHub(), false);
    delete globalThis.document;
    assert.equal(mods.hub.isDemoHub(), false);
  } finally {
    if (saved !== undefined) globalThis.document = saved;
  }
});

test("60: main.jsx sends /signin and /app on a demo hub to the notice, never a silent redirect to /demo", () => {
  const main = read("./main.jsx");
  assert.doesNotMatch(main, /<Redirect to=\{DEMO\}/);
  assert.match(main, /isDemoHub\(\)\) return <DemoHubNotice/);
  assert.match(main, /auth\.status === "demo-hub"\) return <DemoHubNotice/);
});

// ---- 61: plain words --------------------------------------------------------------------------------------------

const JARGON = [/\bhead\b/, /\btail\b/, /membership epoch/i, /heartbeat every/i, /primal residual/i, /\bepsilon\b/i,
  /\bb=2\b/i, /compare_engines/, /\bd = \d/, /\/update\b/];

test("61: no demo page speaks engine jargon", () => {
  const pages = {
    topology: render("topology", { snapshot: MID }),
    training: render("training", { snapshot: END }),
    communication: render("comm", { snapshot: END }),
    audit: render("audit", { snapshot: END }),
  };
  for (const [page, html] of Object.entries(pages)) {
    // tooltips (<title>) and data-* attributes may keep the expert terms; the words on the page may not
    const words = text(html.replace(/<title>[^<]*<\/title>/g, ""));
    for (const j of JARGON) assert.doesNotMatch(words, j, `${page}: ${j}`);
  }
});

test("61: the topology keeps head/tail for experts only, and no gold blob sits behind a hospital", () => {
  const html = render("topology", { snapshot: MID });
  assert.match(html, /data-role="head"/);
  assert.doesNotMatch(html, /topo__blob|blob-gold/);
  assert.match(text(html), /4 of 4 hospitals in the chain online/);
});

test("61: the agreement chart is explained in a line, and names the hospital whose joining changed the chain", () => {
  const out = text(render("consensus", { snapshot: END }));
  assert.match(out, /Agreement between neighbours/);
  assert.match(out, /stays under the dotted line \(0\.001\) for 3 rounds in a row/);
  assert.match(out, /The hospitals agreed at round 127/);
  assert.match(out, /The chain changed when Hospital D joined \(round 20\)/);
});

test("61: the engine is one line of plain text in the demo, not a row of engine buttons", () => {
  const html = render("comm", { snapshot: END });
  assert.doesNotMatch(html, /data-testid="engine-chip"/);
  assert.match(text(html), /Engine: 2-bit Q-GADMM, the default/);
  assert.match(text(render("training", { snapshot: END })), /Engine: 2-bit Q-GADMM, the default/);
});

test("61: the audit log says each hospital logs its own copy, and whose each run-wide row is", () => {
  const out = text(render("audit", { snapshot: END }));
  assert.match(out, /Each hospital keeps its own log/);
  assert.match(out, /run completed \(Hospital [A-D]\)/);
});

test("61: the demo's run bar is plain (Run 1 · training, Run 1 · finished), never the run id and engine", () => {
  assert.equal(mods.copy.demoRunLabel(MID.run), "Run 1 · training");
  assert.equal(mods.copy.demoRunLabel(END.run), "Run 1 · finished");
  assert.equal(mods.copy.demoRunLabel(null), "No training run yet");
  assert.match(read("./App.jsx"), /readOnly \? demoRunLabel\(run\)/);
});

test("61: the organiser console keeps its exact terms (the plain words are the read-only demo's)", () => {
  const consoleOut = text(render("consensus", { snapshot: END }, { readOnly: false }));
  assert.match(consoleOut, /Primal residual per edge/);
  assert.match(render("comm", { snapshot: END }, { readOnly: false }), /data-testid="engine-chip"/);
});

// ---- 62: phone ---------------------------------------------------------------------------------------------------

const DEMO_CSS = read("./demo.css");
const phoneRules = () => {
  const at = DEMO_CSS.indexOf("@media (max-width: 600px)");
  assert.ok(at >= 0, "demo.css has a phone section");
  return DEMO_CSS.slice(at);
};
const hides = (css, selector) => new RegExp(`${selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}[^{]*\\{[^}]*display:\\s*none`).test(css);

test("62: on a phone the demo's pages are a bottom bar, and the header's row of pages is hidden", () => {
  const bar = render("shell", { route: "/demo/training" }, { name: "DemoBottomBar" });
  assert.equal((bar.match(/<a /g) || []).length, 5);
  assert.match(bar, /aria-current="page"[^>]*>|data-page="training"/);
  const header = render("shell", { route: "/demo", connection: "live" }, { name: "DemoHeader" });
  assert.match(header, /class="nav demo-nav"/);
  const css = phoneRules();
  assert.ok(hides(css, ".demo-nav"), "header row hidden on a phone");
  assert.match(css, /\.demo-bottom-bar\s*\{[^}]*position:\s*fixed[^}]*display:\s*grid/);
  assert.ok(hides(DEMO_CSS.slice(0, DEMO_CSS.indexOf("@media")), ".demo-bottom-bar"), "bar hidden above phone width");
});

test("62: on a phone the chain is one hospital a row, with its status in words, instead of the shrunk drawing", () => {
  const html = render("topology", { snapshot: MID });
  const rows = html.match(/class="topo-rows__item"/g) || [];
  assert.equal(rows.length, 4);
  assert.match(text(html), /1\. Hospital A Online round \d+ \/ \d+ patients/);
  const css = phoneRules();
  assert.ok(hides(css, ".topology .topo,"), "the drawing is hidden on a phone");
  assert.match(css, /\.topo-rows\s*\{[^}]*display:\s*block/);
});

test("62: on a phone no corner drawing sits under a page title", () => {
  const css = phoneRules();
  for (const accent of [".topology__accent", ".training__accent", ".comm__accent"]) assert.match(css, new RegExp(`\\${accent}[,\\s]`));
  assert.match(css, /\.comm__accent\s*\{\s*display:\s*none/);
});

test("62: on a phone the audit log is stacked, labelled rows", () => {
  const html = render("audit", { snapshot: END });
  const cells = html.match(/<td[^>]*>/g).filter((td) => !/journal__empty/.test(td));
  assert.ok(cells.length > 7);
  for (const td of cells) assert.match(td, /data-label="[A-Z][a-z]+"/);
  const css = phoneRules();
  assert.match(css, /\.journal td\s*\{[^}]*display:\s*block/);
  assert.match(css, /\.journal td\[data-label\]::before\s*\{[^}]*content:\s*attr\(data-label\)/);
});

// ---- 63: focus, contrast, skip link -----------------------------------------------------------------------------

const TOKENS = fs.readFileSync(new URL("../../design/tokens.css", import.meta.url), "utf8");
const token = (name) => TOKENS.match(new RegExp(`--${name}:\\s*(#[0-9a-f]{6})`, "i"))[1];
const luminance = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a, b) => {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};
const colourOf = (css, selector, prop) => {
  const rule = css.match(new RegExp(`${selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*\\{([^}]*)\\}`));
  assert.ok(rule, `${selector} has a rule`);
  return rule[1].match(new RegExp(`${prop}:[^;]*var\\(--([a-z-]+)\\)`))[1];
};

test("63: a focused pill or landing link has a ring of at least 3:1 against the cream page", () => {
  const cream = token("color-cream-paper");
  const pill = token(colourOf(read("./styles.css"), ".pill:focus-visible", "outline"));
  assert.ok(contrast(pill, cream) >= 3, `pill ring ${pill} on ${cream}: ${contrast(pill, cream).toFixed(2)}`);
  const link = token(colourOf(read("./pages/Landing.css"), ".landing__link:focus-visible", "outline"));
  assert.ok(contrast(link, cream) >= 3, `link ring ${link}: ${contrast(link, cream).toFixed(2)}`);
});

test("63: the bytes chart's legend words are ink (4.5:1 on white), whatever the swatch's colour", () => {
  const legend = renderToStaticMarkup(mods.comm.legendText("Actually sent"));
  assert.match(legend, /class="comm-legend__text"/);
  const ink = token(colourOf(DEMO_CSS, ".comm-legend__text", "color"));
  assert.ok(contrast(ink, token("color-pure-white")) >= 4.5);
  assert.match(read("./pages/Communication.jsx"), /<Legend formatter=\{legendText\}/);
});

test("63: every public page, the demo and the console start with a skip link to <main id=\"main\">", () => {
  const first = (html) => html.match(/<a [^>]*>/)?.[0] || "";
  const pages = {
    landing: render("landing", { demoHub: false }, { readOnly: false }),
    guide: render("publicPage", { path: "/join", demoHub: false }, { readOnly: false }),
    notice: render("notice", {}, { readOnly: false }),
    demo: render("shell", { route: "/demo", connection: "live" }, { name: "DemoHeader" }),
  };
  for (const [page, html] of Object.entries(pages)) {
    assert.match(first(html), /class="skip-link" href="#main"/, page);
    if (page !== "demo") assert.match(html, /<main[^>]* id="main"/, page);
  }
  const app = read("./App.jsx");
  assert.match(app, /<SkipLink \/>\s*<ConsoleHeader/);
  assert.match(app, /<main [^>]*id="main"/);
  assert.match(read("./styles.css"), /\.skip-link:focus,\s*\.skip-link:focus-visible\s*\{[^}]*top:/);
});
