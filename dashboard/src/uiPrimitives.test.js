// node --test: the app primitives (src/ui/). Each is rendered for real through Vite's SSR loader (the project's own
// JSX transform and aliases) and checked for its markup, its accessibility attributes and its states. The dialog's
// DOM steps (open, close, focus, backdrop) live in src/ui/dialog.js and run here against stand-in elements.

import { after, before, describe, test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let ui;
let dialog;
let gallery;
let routes;
let dialogComponent;

// Swaps Dialog.jsx's "react" import for stand-in hooks the Dialog component tests drive (globalThis.__testHooks).
const TEST_HOOKS = "virtual:test-hooks";
const testHooks = {
  name: "test-hooks",
  enforce: "pre",
  resolveId: (id) => (id === TEST_HOOKS ? id : null),
  load(id) {
    if (id !== TEST_HOOKS) return null;
    return [
      "export const useRef = (v) => globalThis.__testHooks.ref(v);",
      "export const useId = () => globalThis.__testHooks.id();",
      "export const useEffect = (fn, deps) => globalThis.__testHooks.effect(fn, deps);",
    ].join("\n");
  },
  transform(code, id) {
    if (!id.endsWith("/src/ui/Dialog.jsx?hooks")) return null;
    return code.replace(/from\s*(["'])react\1/, `from "${TEST_HOOKS}"`);
  },
};

before(async () => {
  server = await createServer({
    configFile: new URL("../vite.config.js", import.meta.url).pathname,
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
    plugins: [testHooks],
  });
  ui = await server.ssrLoadModule("/src/ui/index.js");
  dialog = await server.ssrLoadModule("/src/ui/dialog.js");
  gallery = await server.ssrLoadModule("/src/gallery/Gallery.jsx");
  routes = await server.ssrLoadModule("/src/routes.js");
  dialogComponent = await server.ssrLoadModule("/src/ui/Dialog.jsx?hooks");
});

after(() => server?.close());

const html = (type, props = {}, ...children) => renderToStaticMarkup(createElement(type, props, ...children));
const text = (markup) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ").trim();
// the value of attribute name on the first tag matching tagPattern
function attr(markup, tagPattern, name) {
  const tag = markup.match(new RegExp(`<${tagPattern}[^>]*>`));
  assert.ok(tag, `a <${tagPattern}> tag`);
  const m = tag[0].match(new RegExp(`\\s${name}="([^"]*)"`));
  return m ? m[1] : undefined;
}
const fakeEvent = () => {
  const e = { prevented: false };
  e.preventDefault = () => { e.prevented = true; };
  return e;
};

describe("Button", () => {
  test("renders each variant as a type=button pill with its words", () => {
    for (const variant of ui.BUTTON_VARIANTS) {
      const out = html(ui.Button, { variant }, "Go");
      assert.match(out, new RegExp(`class="ui-btn ui-btn--${variant}"`), variant);
      assert.equal(attr(out, "button", "type"), "button");
      assert.equal(text(out), "Go");
    }
    assert.match(html(ui.Button, { variant: "nonsense" }, "Go"), /ui-btn--primary/, "unknown variant falls back");
    assert.match(html(ui.Button, { size: "sm", block: true }, "Go"), /ui-btn--sm ui-btn--block/);
    assert.equal(attr(html(ui.Button, { type: "submit" }, "Send"), "button", "type"), "submit");
  });

  test("disabled stays focusable: aria-disabled, no disabled attribute, and the click is swallowed", () => {
    let clicks = 0;
    const out = html(ui.Button, { disabled: true, "aria-describedby": "why" }, "Start");
    assert.equal(attr(out, "button", "aria-disabled"), "true");
    assert.equal(attr(out, "button", "disabled"), undefined);
    assert.equal(attr(out, "button", "aria-describedby"), "why");
    const el = ui.Button({ disabled: true, onClick: () => clicks++, children: "Start" });
    const e = fakeEvent();
    el.props.onClick(e);
    assert.equal(clicks, 0);
    assert.ok(e.prevented, "a disabled submit button does not submit its form");
  });

  test("an enabled button passes its click through", () => {
    let clicks = 0;
    const el = ui.Button({ onClick: () => clicks++, children: "Go" });
    const e = fakeEvent();
    el.props.onClick(e);
    assert.equal(clicks, 1);
    assert.equal(e.prevented, false);
    assert.equal(attr(html(ui.Button, {}, "Go"), "button", "aria-disabled"), undefined);
  });

  test("busy shows a hidden spinner, says aria-busy and swallows clicks", () => {
    let clicks = 0;
    const out = html(ui.Button, { busy: true }, "Saving");
    assert.equal(attr(out, "button", "aria-busy"), "true");
    assert.equal(attr(out, "button", "aria-disabled"), "true");
    assert.match(out, /<span class="ui-btn__spin" aria-hidden="true">/);
    ui.Button({ busy: true, onClick: () => clicks++ }).props.onClick(fakeEvent());
    assert.equal(clicks, 0);
  });

  test("with href it is a link; disabled, the link has no href", () => {
    assert.equal(attr(html(ui.Button, { href: "/x", variant: "text" }, "More"), "a", "href"), "/x");
    const off = html(ui.Button, { href: "/x", disabled: true }, "More");
    assert.equal(attr(off, "a", "href"), undefined);
    assert.equal(attr(off, "a", "aria-disabled"), "true");
    assert.equal(attr(off, "a", "role"), "link");
  });
});

describe("Status", () => {
  test("is always a hidden dot plus words, for every tone", () => {
    for (const tone of ui.STATUS_TONES) {
      const out = html(ui.Status, { tone, label: "Online" });
      assert.match(out, new RegExp(`class="ui-status ui-status--${tone}"`));
      assert.match(out, /<span class="ui-status__dot" aria-hidden="true">/);
      assert.equal(text(out), "Online");
    }
    assert.match(html(ui.Status, { tone: "bogus", label: "x" }), /ui-status--idle/);
  });

  test("refuses to render colour alone", () => {
    for (const label of [undefined, null, "", "   "]) {
      assert.throws(() => html(ui.Status, { tone: "ok", label }), /needs words/, String(label));
    }
    assert.equal(text(html(ui.Status, { label: 0 })), "0", "a number is words");
  });

  test("detail adds a quieter second part; live makes it a status region, off by default", () => {
    const out = html(ui.Status, { tone: "attention", label: "Offline since 09:12", detail: "3 h ago" });
    assert.equal(text(out), "Offline since 09:12 3 h ago");
    assert.equal(attr(out, "span", "role"), undefined);
    assert.equal(attr(html(ui.Status, { label: "Training", live: true }), "span", "role"), "status");
  });
});

describe("Tag", () => {
  test("carries its words and a tone class", () => {
    for (const tone of ui.TAG_TONES) {
      const out = html(ui.Tag, { tone }, "Ready");
      assert.match(out, new RegExp(`class="ui-tag ui-tag--${tone}"`));
      assert.equal(text(out), "Ready");
    }
    assert.match(html(ui.Tag, {}, "x"), /ui-tag--neutral/);
  });
});

describe("Banner", () => {
  test("speaks its tone before the title, so colour is not the only signal", () => {
    const words = { info: "Note", ok: "Done", attention: "Needs attention", alarm: "Urgent" };
    for (const tone of ui.BANNER_TONES) {
      const out = html(ui.Banner, { tone, title: "Something happened." });
      assert.match(out, new RegExp(`class="ui-banner ui-banner--${tone}"`));
      assert.match(out, /class="ui-banner__mark" aria-hidden="true"/);
      assert.match(text(out), new RegExp(`${words[tone]}: Something happened\\.`));
    }
  });

  test("an alarm interrupts (alert); the others are polite (status)", () => {
    assert.equal(attr(html(ui.Banner, { tone: "alarm", title: "t" }), "div", "role"), "alert");
    for (const tone of ["info", "ok", "attention"]) {
      assert.equal(attr(html(ui.Banner, { tone, title: "t" }), "div", "role"), "status", tone);
    }
  });

  test("renders its body and actions only when given", () => {
    const bare = html(ui.Banner, { title: "t" });
    assert.doesNotMatch(bare, /ui-banner__text|ui-banner__actions/);
    const full = html(ui.Banner, { title: "t", actions: createElement(ui.Button, null, "Fix") }, "What to do.");
    assert.match(full, /class="ui-banner__text">What to do\./);
    assert.match(full, /class="ui-banner__actions"><button/);
  });
});

describe("Card", () => {
  test("a titled card is a region named by its heading", () => {
    const out = html(ui.Card, { id: "members", title: "Members", eyebrow: "Network", lead: "Who is in." }, "body");
    assert.equal(attr(out, "section", "aria-labelledby"), "members-title");
    assert.match(out, /<h2 id="members-title" class="ui-card__title">Members<\/h2>/);
    assert.match(out, /<p class="ui-eyebrow">Network<\/p>/);
    assert.match(out, /ui-card__lead">Who is in\./);
  });

  test("without an id, a titled card is still named by its heading", () => {
    const out = html(ui.Card, { title: "Members" });
    const labelled = attr(out, "section", "aria-labelledby");
    assert.ok(labelled);
    assert.match(out, new RegExp(`<h2 id="${labelled}" class="ui-card__title">Members</h2>`));
  });

  test("variants, heading level, element and actions", () => {
    assert.match(html(ui.Card, { variant: "tinted" }), /class="ui-card ui-card--tinted"/);
    assert.match(html(ui.Card, { variant: "dashed" }), /class="ui-card ui-card--dashed"/);
    assert.match(html(ui.Card, { as: "div", title: "T", titleAs: "h3" }), /^<div class="ui-card" aria-labelledby="[^"]+"><div class="ui-card__head">.*<h3/);
    assert.doesNotMatch(html(ui.Card, {}, "x"), /ui-card__head|aria-labelledby/);
    assert.match(html(ui.Card, { title: "T", actions: "A" }), /class="ui-card__actions">A</);
  });
});

describe("Tile", () => {
  test("shows a label, a value and an optional detail", () => {
    const out = html(ui.Tile, { label: "Members", value: "4", detail: "3 online" });
    assert.equal(text(out), "Members 4 3 online");
    assert.equal(attr(out, "div", "aria-busy"), undefined);
  });

  test("while loading: a hidden placeholder bar, aria-busy, and the word Loading for screen readers", () => {
    const out = html(ui.Tile, { label: "Members", value: "4", loading: true });
    assert.equal(attr(out, "div", "aria-busy"), "true");
    assert.match(out, /class="ui-skeleton__bar ui-tile__placeholder" aria-hidden="true"/);
    assert.equal(text(out), "Members Loading");
  });
});

describe("EmptyState", () => {
  test("says what is empty, why, and offers the next step", () => {
    const out = html(ui.EmptyState, {
      icon: "*", title: "No members yet", action: createElement(ui.Button, null, "Invite"),
    }, createElement("p", null, "Invite your first one."));
    assert.match(out, /class="ui-empty__icon" aria-hidden="true"/);
    assert.match(out, /<h2 class="ui-empty__title">No members yet<\/h2>/);
    assert.match(out, /class="ui-empty__action"><button/);
    assert.equal(text(out), "* No members yet Invite your first one. Invite");
    assert.match(html(ui.EmptyState, { title: "t", titleAs: "h3" }), /<h3 class="ui-empty__title">/);
  });
});

describe("Skeleton", () => {
  test("is a polite status region that says Loading; its bars are hidden", () => {
    const out = html(ui.Skeleton, { lines: 3 });
    assert.equal(attr(out, "div", "role"), "status");
    assert.equal(attr(out, "div", "aria-live"), "polite");
    assert.equal(text(out), "Loading");
    assert.equal([...out.matchAll(/class="ui-skeleton__bar[^"]*" aria-hidden="true"/g)].length, 3);
    assert.equal([...out.matchAll(/ui-skeleton__bar--short/g)].length, 1, "the last line is shorter");
  });

  test("its label and line count can change; at least one bar", () => {
    assert.equal(text(html(ui.Skeleton, { label: "Loading members" })), "Loading members");
    assert.equal([...html(ui.Skeleton, { lines: 0 }).matchAll(/ui-skeleton__bar/g)].length, 1);
    assert.doesNotMatch(html(ui.Skeleton, { lines: 1 }), /--short/);
  });
});

describe("fields", () => {
  test("a text field: its label points at the input; a hint describes it", () => {
    const out = html(ui.TextField, { id: "name", label: "Name", hint: "As they call themselves." });
    assert.equal(attr(out, "label", "for"), "name");
    assert.equal(attr(out, "input", "id"), "name");
    assert.equal(attr(out, "input", "aria-describedby"), "name-hint");
    assert.equal(attr(out, "input", "aria-invalid"), undefined);
    assert.match(out, /<p id="name-hint" class="ui-field__hint">/);
  });

  test("an error marks the input invalid and is read with it, after the hint", () => {
    const out = html(ui.TextField, { id: "code", label: "Code", hint: "h", error: "That code has expired." });
    assert.equal(attr(out, "input", "aria-invalid"), "true");
    assert.equal(attr(out, "input", "aria-describedby"), "code-hint code-error");
    assert.match(out, /class="ui-field ui-field--error"/);
    assert.match(text(out), /! That code has expired\./);
    assert.match(out, /class="ui-field__error-mark" aria-hidden="true"/);
  });

  test("required says so in words; disabled and mono states", () => {
    const req = html(ui.TextField, { id: "n", label: "Name", required: true });
    assert.match(text(req), /Name \(required\)/);
    assert.match(req, /<input[^>]*required=""/);
    const off = html(ui.TextField, { id: "n", label: "Name", disabled: true });
    assert.match(off, /<input[^>]*disabled=""/);
    assert.match(off, /ui-field--disabled/);
    assert.match(html(ui.TextField, { id: "n", label: "Code", mono: true }), /class="ui-input ui-input--mono"/);
  });

  test("without an id, the label still points at its input", () => {
    const out = html(ui.TextField, { label: "Name" });
    assert.ok(attr(out, "input", "id"));
    assert.equal(attr(out, "label", "for"), attr(out, "input", "id"));
  });

  test("a select field wires its options and states the same way", () => {
    const out = html(ui.SelectField, { id: "exp", label: "Expires", error: "Pick one" },
      createElement("option", { value: "4" }, "4 hours"));
    assert.equal(attr(out, "label", "for"), "exp");
    assert.equal(attr(out, "select", "aria-invalid"), "true");
    assert.equal(attr(out, "select", "aria-describedby"), "exp-error");
    assert.match(out, /<option value="4">4 hours<\/option>/);
  });

  test("a checkbox: native, labelled, with its hint and error tied to it", () => {
    const out = html(ui.Checkbox, { id: "ack", label: "I understand", hint: "h", error: "Tick this", disabled: true });
    assert.equal(attr(out, "input", "type"), "checkbox");
    assert.equal(attr(out, "label", "for"), "ack");
    assert.equal(attr(out, "input", "aria-describedby"), "ack-hint ack-error");
    assert.equal(attr(out, "input", "aria-invalid"), "true");
    assert.match(out, /<input[^>]*disabled=""/);
  });

  test("a checkbox sits inside its label, so the whole line is the target", () => {
    const out = html(ui.Checkbox, { id: "ack", label: "I understand" });
    assert.match(out, /<label for="ack" class="ui-check__label"><input type="checkbox"[^>]*id="ack"/);
  });

  test("a caller's own aria-describedby is added after the hint and error, not instead of them", () => {
    const text_ = html(ui.TextField, { id: "n", label: "N", hint: "h", error: "e", "aria-describedby": "extra" });
    assert.equal(attr(text_, "input", "aria-describedby"), "n-hint n-error extra");
    const sel = html(ui.SelectField, { id: "s", label: "S", hint: "h", "aria-describedby": "extra" });
    assert.equal(attr(sel, "select", "aria-describedby"), "s-hint extra");
    const box = html(ui.Checkbox, { id: "c", label: "C", error: "e", "aria-describedby": "extra" });
    assert.equal(attr(box, "input", "aria-describedby"), "c-error extra");
  });

  test("a choice group: a fieldset with a legend, native radios, one checked, descriptions tied", () => {
    const out = html(ui.ChoiceGroup, {
      legend: "Where is the data?", name: "src", value: "db", onChange() {}, required: true, error: "Choose one",
      options: [
        { value: "file", label: "A file", description: "CSV." },
        { value: "db", label: "A database" },
        { value: "later", label: "Later", disabled: true },
      ],
    });
    assert.match(out, /^<fieldset class="ui-choices ui-field--error"/);
    assert.equal(attr(out, "fieldset", "aria-describedby"), "src-error");
    assert.equal(attr(out, "fieldset", "aria-required"), "true");
    assert.match(text(out), /Where is the data\? \(required\)/);
    const radios = [...out.matchAll(/<input[^>]*>/g)].map((m) => m[0]);
    assert.equal(radios.length, 3);
    assert.ok(radios.every((r) => /type="radio"/.test(r) && /name="src"/.test(r)));
    assert.match(radios[1], /checked=""/);
    assert.doesNotMatch(radios[0], /checked=""/);
    assert.match(radios[0], /aria-describedby="src-file-desc"/);
    assert.match(radios[2], /disabled=""/);
    assert.match(out, /for="src-db" class="ui-choice ui-choice--selected"/);
  });
});

describe("Dialog", () => {
  const actions = () => createElement(ui.Button, null, "OK");

  test("is a native dialog, modal, named by its title and described by its description", () => {
    const out = html(ui.Dialog, { open: false, title: "Remove this member?", description: "They keep their data.", actions: actions() }, "body");
    assert.match(out, /^<dialog class="ui-dialog"/);
    assert.equal(attr(out, "dialog", "aria-modal"), "true");
    const titleId = attr(out, "dialog", "aria-labelledby");
    const descId = attr(out, "dialog", "aria-describedby");
    assert.ok(titleId && descId);
    assert.match(out, new RegExp(`<h2 id="${titleId}" class="ui-dialog__title">Remove this member\\?</h2>`));
    assert.match(out, new RegExp(`<p id="${descId}" class="ui-dialog__desc">They keep their data\\.</p>`));
    assert.match(out, /class="ui-dialog__actions"><button/);
    assert.match(out, /class="ui-dialog__grip" aria-hidden="true"/);
  });

  test("rendered closed (showModal opens it in the browser); no description, no aria-describedby", () => {
    const out = html(ui.Dialog, { open: true, title: "T" });
    assert.doesNotMatch(out, /<dialog[^>]*\sopen/);
    assert.equal(attr(out, "dialog", "aria-describedby"), undefined);
    assert.equal(attr(out, "dialog", "role"), undefined);
  });

  test("alert makes it an alertdialog", () => {
    assert.equal(attr(html(ui.Dialog, { open: false, title: "T", alert: true }), "dialog", "role"), "alertdialog");
  });
});

// A stand-in page and <dialog>: enough of the DOM for the dialog's steps, logging what happens to focus.
function fakeDom({ autofocus = false } = {}) {
  const log = [];
  const classes = new Set();
  const doc = {
    documentElement: { dataset: {}, classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c) } },
  };
  const opener = { isConnected: true, focus: () => log.push("opener focus") };
  const target = { focus: () => log.push("autofocus") };
  // no show(): a non-modal open would throw here, so every open must go through showModal (inert page, Tab trapped)
  const el = {
    open: false,
    dataset: {},
    showModal() {
      if (this.open) throw new Error("InvalidStateError: already open");
      this.open = true;
      log.push("showModal");
    },
    close() { this.open = false; log.push("close"); },
    querySelector: (sel) => (sel === dialog.AUTOFOCUS && autofocus ? target : null),
    getBoundingClientRect: () => ({ left: 100, right: 500, top: 50, bottom: 300 }),
  };
  doc.activeElement = opener;
  const locked = () => classes.has(dialog.LOCK_CLASS);
  return { log, classes, doc, opener, el, locked };
}

describe("dialog DOM steps", () => {
  test("open: modal, focus to the data-autofocus element, page locked; returns the opener", () => {
    const { log, doc, opener, el, locked } = fakeDom({ autofocus: true });
    assert.equal(dialog.openDialog(el, doc), opener);
    assert.deepEqual(log, ["showModal", "autofocus"]);
    assert.ok(locked());
  });

  test("open twice does not call showModal again (it would throw on an open dialog)", () => {
    const { log, doc, el } = fakeDom();
    dialog.openDialog(el, doc);
    dialog.openDialog(el, doc);
    assert.deepEqual(log, ["showModal"]);
    assert.equal(doc.documentElement.dataset.uiDialogs, "1", "and locks the page once");
  });

  test("close: closes, unlocks the page and gives focus back to the opener", () => {
    const { log, doc, opener, el, locked } = fakeDom();
    const back = dialog.openDialog(el, doc);
    dialog.closeDialog(el, back, doc);
    assert.deepEqual(log, ["showModal", "close", "opener focus"]);
    assert.ok(!locked());
    // an opener that left the page is not focused
    log.length = 0;
    opener.isConnected = false;
    dialog.openDialog(el, doc);
    dialog.closeDialog(el, opener, doc);
    assert.deepEqual(log, ["showModal", "close"]);
  });

  test("close after the browser already closed it still unlocks and restores focus", () => {
    const { log, doc, opener, el, locked } = fakeDom();
    dialog.openDialog(el, doc);
    el.open = false; // Escape, <form method="dialog">, dialog.close()
    dialog.closeDialog(el, opener, doc);
    assert.ok(!locked());
    assert.deepEqual(log, ["showModal", "opener focus"]);
  });

  test("close is idempotent, and a never-opened dialog's close leaves another's lock alone", () => {
    const { log, doc, opener, el, locked } = fakeDom();
    const other = { ...fakeDom().el, dataset: {} };
    dialog.openDialog(el, doc);
    dialog.closeDialog(other, opener, doc);
    assert.ok(locked(), "a closed sibling does not unlock the open dialog's page");
    dialog.closeDialog(el, opener, doc);
    dialog.closeDialog(el, opener, doc);
    assert.deepEqual(log, ["showModal", "close", "opener focus"], "focus goes back once");
    assert.ok(!locked());
  });

  test("stacked dialogs: closing the top one keeps the page locked for the one below", () => {
    const { doc, opener, el, locked } = fakeDom();
    const top = fakeDom().el;
    dialog.openDialog(el, doc);
    dialog.openDialog(top, doc);
    dialog.closeDialog(top, opener, doc);
    assert.ok(locked());
    dialog.closeDialog(el, opener, doc);
    assert.ok(!locked());
  });

  test("Escape (cancel) is always prevented, and closes only through the caller, only when dismissible", () => {
    let closes = 0;
    const onClose = () => closes++;
    const e = fakeEvent();
    dialog.handleCancel(e, { dismissible: true, onClose });
    assert.ok(e.prevented, "the browser must not close it behind the caller's back");
    assert.equal(closes, 1);
    const kept = fakeEvent();
    dialog.handleCancel(kept, { dismissible: false, onClose });
    assert.ok(kept.prevented);
    assert.equal(closes, 1, "a dialog that must be answered ignores Escape");
  });

  test("a native close of a dismissible dialog unlocks, restores focus and tells the caller", () => {
    const { log, doc, opener, el, locked } = fakeDom();
    let closes = 0;
    dialog.openDialog(el, doc);
    el.open = false;
    dialog.handleNativeClose(el, { wanted: true, dismissible: true, onClose: () => closes++, opener, doc });
    assert.equal(closes, 1);
    assert.ok(!locked(), "page scrolling is released");
    assert.deepEqual(log, ["showModal", "opener focus"]);
  });

  test("a stale native close that arrives after the dialog reopened (StrictMode) is ignored", () => {
    const { doc, opener, el, locked } = fakeDom();
    let closes = 0;
    dialog.openDialog(el, doc); // reopened: open again by the time the event lands
    dialog.handleNativeClose(el, { wanted: true, dismissible: true, onClose: () => closes++, opener, doc });
    assert.equal(closes, 0);
    assert.ok(el.open && locked());
  });

  test("a native close the caller asked for (wanted false) does nothing more", () => {
    const { log, doc, opener, el } = fakeDom();
    let closes = 0;
    dialog.handleNativeClose(el, { wanted: false, dismissible: true, onClose: () => closes++, opener, doc });
    assert.equal(closes, 0);
    assert.deepEqual(log, []);
  });

  test("a dialog that must be answered opens again after a native close, without telling the caller", () => {
    const { log, doc, opener, el, locked } = fakeDom();
    let closes = 0;
    dialog.openDialog(el, doc);
    el.open = false;
    dialog.handleNativeClose(el, { wanted: true, dismissible: false, onClose: () => closes++, opener, doc });
    assert.equal(closes, 0);
    assert.ok(el.open && locked());
    assert.deepEqual(log, ["showModal", "showModal"]);
  });

  test("a backdrop click is one outside the dialog's box", () => {
    const rect = { left: 100, right: 500, top: 50, bottom: 300 };
    assert.equal(dialog.isBackdropClick(rect, { clientX: 50, clientY: 100 }), true);
    assert.equal(dialog.isBackdropClick(rect, { clientX: 200, clientY: 400 }), true);
    assert.equal(dialog.isBackdropClick(rect, { clientX: 200, clientY: 100 }), false);
    assert.equal(dialog.isBackdropClick(rect, { clientX: 100, clientY: 50 }), false, "the edge is inside");
  });

  test("a backdrop click closes a dismissible dialog; a press from inside, a click inside or a must-answer one do not", () => {
    const { el } = fakeDom();
    let closes = 0;
    const onClose = () => closes++;
    const outside = { target: el, clientX: 10, clientY: 10 };
    assert.equal(dialog.handleBackdropClick(el, outside, { pressedOnBackdrop: true, dismissible: true, onClose }), true);
    assert.equal(closes, 1);
    assert.equal(dialog.handleBackdropClick(el, outside, { pressedOnBackdrop: false, dismissible: true, onClose }), false);
    assert.equal(dialog.handleBackdropClick(el, { target: {}, clientX: 10, clientY: 10 },
      { pressedOnBackdrop: true, dismissible: true, onClose }), false, "a click on the content");
    assert.equal(dialog.handleBackdropClick(el, { target: el, clientX: 200, clientY: 100 },
      { pressedOnBackdrop: true, dismissible: true, onClose }), false, "inside the box");
    assert.equal(dialog.handleBackdropClick(el, outside, { pressedOnBackdrop: true, dismissible: false, onClose }), false);
    assert.equal(closes, 1);
  });
});

// The <Dialog> component itself, rendered with stand-in hooks (useRef, useId, useEffect) so its effects and
// handlers run against a stand-in <dialog>: removing any of its wiring (Escape, native close, backdrop, open and
// close sync, unmount cleanup) fails a test here.
describe("Dialog component", () => {
  function mountDialog(initial, dom = fakeDom()) {
    const refs = [];
    let effects = [];
    let props = initial;
    let el;
    const cleanups = [];
    globalThis.__testHooks = {
      ref: (v) => {
        const i = refs.length < hookIndex.n + 1 ? refs.push({ current: v }) - 1 : hookIndex.n;
        hookIndex.n++;
        return refs[i];
      },
      id: () => `id${hookIndex.id++}`,
      effect: (fn, deps) => effects.push({ fn, deps }),
    };
    const hookIndex = { n: 0, id: 0 };
    let prev = [];
    const render = (next) => {
      props = next;
      hookIndex.n = 0;
      hookIndex.id = 0;
      effects = [];
      el = dialogComponent.Dialog(props);
      refs[0].current = dom.el; // the <dialog> ref
      effects.forEach((e, i) => {
        const before = prev[i];
        if (before && e.deps && e.deps.every((d, k) => Object.is(d, before.deps[k]))) return;
        const cleanup = e.fn();
        if (cleanup) cleanups.push(cleanup);
      });
      prev = effects;
    };
    const saved = globalThis.document;
    globalThis.document = dom.doc;
    render(initial);
    return {
      ...dom,
      get element() { return el; },
      update: (next) => render({ ...props, ...next }),
      unmount: () => {
        refs[0].current = null; // React detaches refs before passive cleanups
        cleanups.splice(0).forEach((c) => c());
      },
      done: () => { globalThis.document = saved; },
    };
  }

  test("opens as a modal when open, and closes, unlocks and restores focus when the caller closes it", () => {
    const d = mountDialog({ open: true, title: "T", onClose() {} });
    try {
      assert.ok(d.el.open && d.locked());
      d.update({ open: false });
      assert.ok(!d.el.open && !d.locked());
      assert.deepEqual(d.log, ["showModal", "close", "opener focus"]);
    } finally { d.done(); }
  });

  test("Escape asks the caller to close, and is prevented; ignored when it must be answered", () => {
    let closes = 0;
    const d = mountDialog({ open: true, title: "T", onClose: () => closes++ });
    try {
      const e = fakeEvent();
      d.element.props.onCancel(e);
      assert.ok(e.prevented);
      assert.equal(closes, 1);
      d.update({ dismissible: false });
      const kept = fakeEvent();
      d.element.props.onCancel(kept);
      assert.ok(kept.prevented);
      assert.equal(closes, 1);
    } finally { d.done(); }
  });

  test("a native close unlocks the page, restores focus and closes the caller's state", () => {
    let closes = 0;
    const d = mountDialog({ open: true, title: "T", onClose: () => closes++ });
    try {
      d.el.open = false;
      d.element.props.onClose();
      assert.equal(closes, 1);
      assert.ok(!d.locked(), "page scrolling is not left locked");
      d.update({ open: false }); // the caller's state follows
      assert.deepEqual(d.log, ["showModal", "opener focus"], "focus moves back once");
    } finally { d.done(); }
  });

  test("a stale native close after a StrictMode reopen does not close the caller's state", () => {
    let closes = 0;
    const d = mountDialog({ open: true, title: "T", onClose: () => closes++ });
    try {
      d.element.props.onClose(); // the dialog is open again when the event lands
      assert.equal(closes, 0);
      assert.ok(d.el.open);
    } finally { d.done(); }
  });

  test("a must-answer dialog reopens after a native close", () => {
    let closes = 0;
    const d = mountDialog({ open: true, title: "T", dismissible: false, onClose: () => closes++ });
    try {
      d.el.open = false;
      d.element.props.onClose();
      assert.equal(closes, 0);
      assert.ok(d.el.open);
    } finally { d.done(); }
  });

  test("a backdrop click (pressed and released there) closes; one pressed inside does not", () => {
    let closes = 0;
    const d = mountDialog({ open: true, title: "T", onClose: () => closes++ });
    try {
      const outside = { target: d.el, clientX: 10, clientY: 10 };
      d.element.props.onPointerDown({ target: {} });
      d.element.props.onClick(outside);
      assert.equal(closes, 0, "the press started inside");
      d.element.props.onPointerDown({ target: d.el });
      d.element.props.onClick(outside);
      assert.equal(closes, 1);
      d.update({ dismissible: false });
      d.element.props.onPointerDown({ target: d.el });
      d.element.props.onClick(outside);
      assert.equal(closes, 1, "a must-answer dialog ignores the backdrop");
    } finally { d.done(); }
  });

  test("unmounted while open: unlocks the page and gives focus back", () => {
    const d = mountDialog({ open: true, title: "T", onClose() {} });
    try {
      d.unmount();
      assert.ok(!d.locked());
      assert.deepEqual(d.log, ["showModal", "close", "opener focus"]);
    } finally { d.done(); }
  });

  test("a closed dialog mounted beside an open one leaves its lock alone", () => {
    const dom = fakeDom();
    const a = mountDialog({ open: true, title: "A", onClose() {} }, dom);
    a.done();
    const b = mountDialog({ open: false, title: "B", onClose() {} }, { ...dom, el: fakeDom().el });
    try {
      assert.ok(dom.locked());
    } finally { b.done(); }
  });
});

describe("the gallery", () => {
  test("renders every primitive at both widths", () => {
    for (const width of ["desktop", "phone"]) {
      const out = html(gallery.Specimens, { width });
      for (const cls of ["ui-btn--primary", "ui-btn--secondary", "ui-btn--danger", "ui-btn--quiet", "ui-btn--text",
        "ui-status", "ui-tag", "ui-banner", "ui-card", "ui-tile", "ui-empty", "ui-skeleton", "ui-input",
        "ui-check", "ui-choices", "ui-dialog"]) {
        assert.match(out, new RegExp(`class="${cls}[ "]|class="[^"]* ${cls}[ "]`), `${width}: ${cls}`);
      }
      assert.match(out, new RegExp(`data-width="${width}"`));
    }
  });

  test("is not part of the app: no route reaches it and the build has only the app's entry", () => {
    assert.deepEqual(routes.resolve("/gallery"), { kind: "not-found", path: "/gallery" });
    assert.deepEqual(routes.resolve("/gallery.html"), { kind: "not-found", path: "/gallery.html" });
    assert.ok(routes.APP_ROUTES.every((r) => !/gallery/.test(r.path)));
    assert.equal(server.config.build.rollupOptions.input, undefined, "vite builds index.html only");
  });
});
