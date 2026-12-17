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

before(async () => {
  server = await createServer({
    configFile: new URL("../vite.config.js", import.meta.url).pathname,
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  ui = await server.ssrLoadModule("/src/ui/index.js");
  dialog = await server.ssrLoadModule("/src/ui/dialog.js");
  gallery = await server.ssrLoadModule("/src/gallery/Gallery.jsx");
  routes = await server.ssrLoadModule("/src/routes.js");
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

  test("variants, heading level, element and actions", () => {
    assert.match(html(ui.Card, { variant: "tinted" }), /class="ui-card ui-card--tinted"/);
    assert.match(html(ui.Card, { variant: "dashed" }), /class="ui-card ui-card--dashed"/);
    assert.match(html(ui.Card, { as: "div", title: "T", titleAs: "h3" }), /^<div class="ui-card"><div class="ui-card__head">.*<h3/);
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

describe("dialog DOM steps", () => {
  function fakeDom({ autofocus = false } = {}) {
    const log = [];
    const classes = new Set();
    const doc = { documentElement: { classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c) } } };
    const opener = { isConnected: true, focus: () => log.push("opener focus") };
    const target = { focus: () => log.push("autofocus") };
    const el = {
      open: false,
      showModal() { this.open = true; log.push("showModal"); },
      close() { this.open = false; log.push("close"); },
      querySelector: (sel) => (sel === dialog.AUTOFOCUS && autofocus ? target : null),
    };
    doc.activeElement = opener;
    return { log, classes, doc, opener, el };
  }

  test("open: modal, focus to the data-autofocus element, page locked; returns the opener", () => {
    const { log, classes, doc, opener, el } = fakeDom({ autofocus: true });
    assert.equal(dialog.openDialog(el, doc), opener);
    assert.deepEqual(log, ["showModal", "autofocus"]);
    assert.ok(classes.has(dialog.LOCK_CLASS));
  });

  test("open twice does not call showModal again (it would throw on an open dialog)", () => {
    const { log, doc, el } = fakeDom();
    dialog.openDialog(el, doc);
    dialog.openDialog(el, doc);
    assert.deepEqual(log, ["showModal"]);
  });

  test("close: closes, unlocks the page and gives focus back to the opener", () => {
    const { log, classes, doc, opener, el } = fakeDom();
    const back = dialog.openDialog(el, doc);
    dialog.closeDialog(el, back, doc);
    assert.deepEqual(log, ["showModal", "close", "opener focus"]);
    assert.ok(!classes.has(dialog.LOCK_CLASS));
    // an opener that left the page is not focused
    log.length = 0;
    opener.isConnected = false;
    dialog.openDialog(el, doc);
    dialog.closeDialog(el, opener, doc);
    assert.deepEqual(log, ["showModal", "close"]);
  });

  test("a backdrop click is one outside the dialog's box", () => {
    const rect = { left: 100, right: 500, top: 50, bottom: 300 };
    assert.equal(dialog.isBackdropClick(rect, { clientX: 50, clientY: 100 }), true);
    assert.equal(dialog.isBackdropClick(rect, { clientX: 200, clientY: 400 }), true);
    assert.equal(dialog.isBackdropClick(rect, { clientX: 200, clientY: 100 }), false);
    assert.equal(dialog.isBackdropClick(rect, { clientX: 100, clientY: 50 }), false, "the edge is inside");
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
    assert.deepEqual(routes.resolve("/gallery"), { redirect: "/" });
    assert.deepEqual(routes.resolve("/gallery.html"), { redirect: "/" });
    assert.ok(routes.APP_ROUTES.every((r) => !/gallery/.test(r.path)));
    assert.equal(server.config.build.rollupOptions.input, undefined, "vite builds index.html only");
  });
});
