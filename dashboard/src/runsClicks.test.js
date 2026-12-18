// node --test: what the Runs tab's buttons actually send, by pressing them. The Start dialog, Stop and Remove are
// rendered through Vite's SSR loader with React's hooks swapped for a small stand-in (state kept by call order,
// effects run after each render), so a test can tick a box, press a button and read the requests made with fetch:
//   - plain Start sends no force; Start anyway sends { force: true } and only once the box is ticked;
//   - the box starts unticked, and is unticked again whenever the dialog reopens;
//   - Stop and Remove send nothing until their confirmation is pressed, then use the existing routes;
//   - the Network tab's Re-admit sends nothing until its confirmation is pressed, and Cancel sends nothing.

import { after, afterEach, before, beforeEach, describe, test } from "node:test";
import assert from "node:assert/strict";
import { createElement, Fragment } from "react";
import { createServer } from "vite";

// Swaps `from "react"` in the app's own modules for the stand-in hooks below (globalThis.__hooks).
const STUB = "virtual:runs-clicks-hooks";
const hookStub = {
  name: "runs-clicks-hooks",
  enforce: "pre",
  resolveId: (id) => (id === STUB ? id : null),
  load(id) {
    if (id !== STUB) return null;
    return [
      'export * from "react";',
      "const h = () => globalThis.__hooks;",
      "export const useState = (v) => h().useState(v);",
      "export const useEffect = (fn, deps) => h().useEffect(fn, deps);",
      "export const useRef = (v) => h().useRef(v);",
      "export const useId = () => h().useId();",
      "export const useCallback = (fn) => fn;",
      "export const useMemo = (fn) => fn();",
      "export const useContext = (ctx) => ctx._currentValue;",
    ].join("\n");
  },
  transform(code, id) {
    if (!/\/dashboard\/src\/.*\.(js|jsx)$/.test(id.split("?")[0]) || /\.test\.js$/.test(id)) return null;
    return code.replace(/from\s*(["'])react\1/g, `from "${STUB}"`);
  },
};

// The stand-in: hook state by call order across the whole tree (the tree's shape stays the same within a test).
function makeHooks() {
  const H = { store: [], deps: [], effects: [], cleanups: [], i: 0, dirty: false };
  H.useState = (init) => {
    const i = H.i++;
    if (!(i in H.store)) H.store[i] = typeof init === "function" ? init() : init;
    return [H.store[i], (v) => {
      const next = typeof v === "function" ? v(H.store[i]) : v;
      if (!Object.is(next, H.store[i])) H.dirty = true;
      H.store[i] = next;
    }];
  };
  H.useEffect = (fn, deps) => {
    const i = H.i++;
    const prev = H.deps[i];
    if (!prev || !deps || deps.length !== prev.length || deps.some((d, k) => !Object.is(d, prev[k]))) {
      H.deps[i] = deps;
      H.effects.push(fn);
    }
  };
  H.useRef = (v) => {
    const i = H.i++;
    if (!(i in H.store)) H.store[i] = { current: v };
    return H.store[i];
  };
  H.useId = () => `id${H.i++}`;
  return H;
}

// Third-party components (charts) are left unexpanded: they use React's real hooks.
const LEAVE = new Set(["ResidualChart", "MetricChart", "ConsensusModel", "ResponsiveContainer"]);

// The element tree with every app component called through to host elements.
function expand(node) {
  if (Array.isArray(node)) return node.map(expand);
  if (!node || typeof node !== "object" || !("type" in node)) return node;
  if (typeof node.type === "function") {
    if (LEAVE.has(node.type.name)) return null;
    return expand(node.type(node.props));
  }
  if (node.type === Fragment || typeof node.type === "symbol") return expand(node.props.children);
  return { type: node.type, props: { ...node.props, children: expand(node.props.children) } };
}

const all = (tree, pred, out = []) => {
  if (Array.isArray(tree)) tree.forEach((t) => all(t, pred, out));
  else if (tree && typeof tree === "object") {
    if (pred(tree)) out.push(tree);
    all(tree.props?.children, pred, out);
  }
  return out;
};
const byTestId = (tree, id) => all(tree, (n) => n.props?.["data-testid"] === id);
const one = (tree, id) => {
  const found = byTestId(tree, id);
  assert.equal(found.length, 1, `exactly one ${id}`);
  return found[0];
};
const click = (el) => el.props.onClick?.({ preventDefault() {}, button: 0, target: el });
const settle = () => new Promise((r) => setTimeout(r, 0));

let server;
let StartDialog;
let Runs;
let Network;
let H;
let calls;
let answer;

// Render (again, keeping hook state), run the effects, and repeat while they changed state.
function render(type, props) {
  let tree;
  for (let n = 0; n < 6; n++) {
    H.i = 0;
    H.effects = [];
    H.dirty = false;
    tree = expand(createElement(type, props));
    for (const fn of H.effects) {
      const cleanup = fn();
      if (typeof cleanup === "function") H.cleanups.push(cleanup);
    }
    if (!H.dirty) return tree;
  }
  return tree;
}

before(async () => {
  server = await createServer({
    configFile: new URL("../vite.config.js", import.meta.url).pathname,
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
    plugins: [hookStub],
  });
  StartDialog = (await server.ssrLoadModule("/src/components/StartDialog.jsx")).default;
  Runs = (await server.ssrLoadModule("/src/pages/Runs.jsx")).default;
  Network = (await server.ssrLoadModule("/src/pages/Network.jsx")).default;
});

after(() => server?.close());

beforeEach(() => {
  H = makeHooks();
  globalThis.__hooks = H;
  calls = [];
  answer = () => ({ status: 200, body: { status: "ok" } });
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url, method: init.method || "GET", body: init.body === undefined ? undefined : JSON.parse(init.body) });
    const { status, body } = url === "/api/runs" ? { status: 200, body: { runs: [] } } : answer(url, init);
    return { ok: status >= 200 && status < 300, status, json: async () => body };
  };
});

// the requests that act on the network (not the history reads)
const actions = () => calls.filter((c) => c.url !== "/api/runs" && c.method !== "GET");
const done = () => H.cleanups.splice(0).forEach((fn) => fn());
// stop the history's timer even when a test fails part-way, so a failure never hangs the run
afterEach(done);

const NOON = new Date(2026, 11, 17, 12, 0, 0);
const chain = ["a", "b", "c"];
const node = (id, alive, extra = {}) => ({ node_id: id, display_name: `Hospital ${id.toUpperCase()}`,
  status: alive ? "alive" : "down", in_chain: true, chain, epoch: 1, seconds_since_heartbeat: alive ? 1 : 3 * 3600,
  engine: "Q-GADMM b=2", ...extra });
const snap = (nodes, run = null) => ({ generated_at: NOON.toISOString(), nodes,
  topology: { chain, links: [], left: [], epoch: 1 }, run, metrics: {}, consensus: { edges: [] }, comm: {} });
const allOnline = () => snap(chain.map((id) => node(id, true)));
const oneOffline = () => snap([node("a", true), node("b", false), node("c", true)]);

describe("the Start dialog's buttons", () => {
  const dialog = (snapshot, open = true, onClose = () => {}) =>
    render(StartDialog, { open, snapshot, connection: "live", onClose });

  test("plain Start sends a start without force", async () => {
    let closed = false;
    const tree = dialog(allOnline(), true, () => { closed = true; });
    click(one(tree, "start-confirm"));
    await settle();
    assert.deepEqual(actions(), [{ url: "/api/round/start", method: "POST", body: {} }]);
    assert.ok(closed, "the dialog closes once the hospitals took it");
  });

  test("Start anyway sends nothing until the box is ticked, then { force: true }", async () => {
    let tree = dialog(oneOffline());
    assert.equal(one(tree, "start-understand").props.checked, false, "the box starts unticked");
    click(one(tree, "start-force"));
    click(one(tree, "start-force"));
    await settle();
    assert.deepEqual(actions(), [], "pressed twice before the tick: nothing sent");
    one(tree, "start-understand").props.onChange({ target: { checked: true } });
    tree = dialog(oneOffline());
    click(one(tree, "start-force"));
    await settle();
    assert.deepEqual(actions(), [{ url: "/api/round/start", method: "POST", body: { force: true } }]);
    done();
  });

  test("the tick is cleared whenever the dialog opens again", () => {
    let tree = dialog(oneOffline());
    one(tree, "start-understand").props.onChange({ target: { checked: true } });
    tree = dialog(oneOffline());
    assert.equal(one(tree, "start-understand").props.checked, true);
    dialog(oneOffline(), false);
    tree = dialog(oneOffline(), true);
    assert.equal(one(tree, "start-understand").props.checked, false);
  });

  test("a refusal that offers force turns the dialog into Start anyway; the first press never forced", async () => {
    answer = () => ({ status: 409, body: { detail: "The run was not started.", force_available: true,
      stale: [{ node_id: "b", display_name: "Hospital B" }] } });
    let tree = dialog(allOnline());
    click(one(tree, "start-confirm"));
    await settle();
    tree = dialog(allOnline());
    assert.deepEqual(actions(), [{ url: "/api/round/start", method: "POST", body: {} }]);
    click(one(tree, "start-force"));
    await settle();
    assert.equal(actions().length, 1, "still nothing forced before the tick");
    one(tree, "start-understand").props.onChange({ target: { checked: true } });
    answer = () => ({ status: 200, body: { status: "started" } });
    tree = dialog(allOnline());
    click(one(tree, "start-force"));
    await settle();
    assert.deepEqual(actions()[1], { url: "/api/round/start", method: "POST", body: { force: true } });
  });
});

describe("Stop and Remove on the Runs tab", () => {
  const run = (extra = {}) => ({ run_id: "run-13", total_rounds: 400, engine: "Q-GADMM b=2", state: "running",
    missing: [], ...extra });
  const inRun = (id) => node(id, true, { run_id: "run-13", run_state: "running", current_round: 9 });
  const page = (snapshot) => render(Runs, { snapshot, connection: "live", onStart: () => {} });

  test("Stop sends nothing until its confirmation, then stops the run on every hospital", async () => {
    const s = snap(chain.map(inRun), run());
    let tree = page(s);
    click(one(tree, "run-stop"));
    tree = page(s);
    await settle();
    assert.deepEqual(actions(), [], "the Stop button only asks");
    click(one(tree, "stop-confirm"));
    await settle();
    assert.deepEqual(actions(), [{ url: "/api/round/stop", method: "POST", body: {} }]);
    done();
  });

  test("the waiting card's Stop also asks first", async () => {
    const s = snap([inRun("a"), node("b", false), inRun("c")], run({ waiting: { for: ["b"], round: 9 } }));
    let tree = page(s);
    click(one(tree, "waiting-stop"));
    tree = page(s);
    await settle();
    assert.deepEqual(actions(), []);
    click(one(tree, "stop-confirm"));
    await settle();
    assert.deepEqual(actions().map((c) => c.url), ["/api/round/stop"]);
    done();
  });

  test("Remove and continue sends nothing until confirmed, then asks the hub to remove that hospital", async () => {
    const s = snap([inRun("a"), node("b", false), inRun("c")], run({ waiting: { for: ["b"],
      names: { b: "Hospital B" }, round: 9 } }));
    let tree = page(s);
    click(one(tree, "waiting-remove"));
    tree = page(s);
    await settle();
    assert.deepEqual(actions(), [], "the button only asks");
    click(one(tree, "remove-confirm"));
    await settle();
    assert.deepEqual(actions(), [{ url: "/api/admin/members/b/remove", method: "POST", body: {} }]);
    done();
  });
});

describe("Re-admit on the Network tab", () => {
  // b was removed by the organiser and never reached the observer: only the directory's record knows it
  const removed = () => ({ ...snap([node("a", true), node("c", true)]),
    topology: { chain: ["a", "c"], links: [], left: [], epoch: 2 },
    hospitals: [{ node_id: "b", display_name: "Hospital B", enrolled: false, removed: true, removed_by: "arao",
      readmittable: true }] });
  const page = (snapshot) => render(Network, { snapshot, connection: "live", username: "arao", onStart: () => {} });

  test("Re-admit only asks; Cancel sends nothing; the confirmation re-admits that hospital", async () => {
    const s = removed();
    let tree = page(s);
    click(one(tree, "readmit-b"));
    tree = page(s);
    await settle();
    assert.deepEqual(actions(), [], "the Re-admit button only asks");
    const words = (el) => JSON.stringify(el, (k, v) => (typeof v === "function" ? undefined : v));
    assert.match(words(one(tree, "readmit-dialog")), /Re-admit Hospital B to the network\?/, "the dialog asks first");
    const cancel = all(one(tree, "readmit-dialog"), (n) => n.type === "button" && /Cancel/.test(words(n.props.children)));
    click(cancel[0]);
    tree = page(s);
    await settle();
    assert.deepEqual(actions(), [], "Cancel sends nothing");
    click(one(tree, "readmit-b"));
    tree = page(s);
    click(one(tree, "readmit-confirm"));
    await settle();
    assert.deepEqual(actions(), [{ url: "/api/admin/members/b/readmit", method: "POST", body: {} }]);
    done();
  });
});
