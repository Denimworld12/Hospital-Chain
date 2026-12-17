// node --test: the Runs tab (pages/Runs.jsx, runs.js) and the Start dialog (components/StartDialog.jsx).
// The pure words are tested directly; the page and the dialog are rendered for real through Vite's SSR loader
// (the project's own JSX transform and aliases).
//   - the next-run card: Start disabled with R3's plain reason beside it, and for an offline member the separate
//     Remove and Start anyway choices;
//   - Start anyway: an explicit acknowledgement before the (never primary) button works, and the start recorded
//     under the organiser's name;
//   - the live run shows each hospital's status only, never its scores;
//   - a waiting run (the run-wait engine's snapshot.run.waiting) has Remove-and-continue and Stop on the card;
//   - a finished run says plainly why it ended without agreement (wait limit, stopped, a member removed).

import { after, before, describe, test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import { agreementText, finishedRun, historyTags, hospitalRunStatus, liveHospitals, runProgress, startAnywayWithout,
  waitingNotice } from "./runs.js";

// 12:00 on the test machine's own clock, so the HH:MM reads the same in any timezone
const NOON = new Date(2026, 11, 17, 12, 0, 0);
const at = (h, m) => new Date(2026, 11, 17, h, m, 0).getTime() / 1000;
const chain = ["a", "b", "c"];
const NAMES = { a: "Harbour General", b: "St Mary's", c: "Northfield Clinic" };
const node = (id, status, extra = {}) => ({ node_id: id, display_name: NAMES[id], status, in_chain: true, chain,
  epoch: 1, seconds_since_heartbeat: status === "alive" ? 1 : 3 * 3600, engine: "Q-GADMM b=2", patients: 100, ...extra });
const base = (nodes, run = null, extra = {}) => ({ generated_at: NOON.toISOString(), nodes,
  topology: { chain, links: ["a|b", "b|c"], left: [], epoch: 1 }, run, metrics: {}, consensus: { edges: [] },
  comm: { bytes_this_round: 6144 }, ...extra });
const allOnline = () => base(chain.map((id) => node(id, "alive")));
const oneOffline = () => base([node("a", "alive"), node("b", "down"), node("c", "alive")]);
const running = (extra = {}) => ({ run_id: "run-13", total_rounds: 400, engine: "Q-GADMM b=2", state: "running",
  missing: [], started_at: NOON.toISOString(), ...extra });
const inRun = (id, round, state = "running", extra = {}) => node(id, "alive",
  { run_id: "run-13", run_state: state, current_round: round, ...extra });

const text = (markup) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&")
  .replace(/\s+/g, " ").trim();

describe("runs.js: the Runs tab's words", () => {
  test("the live run's progress is the furthest round an online hospital reports", () => {
    const s = base([inRun("a", 186), inRun("b", 185), node("c", "down", { current_round: 300 })], running());
    assert.deepEqual(runProgress(s), { round: 186, total: 400, percent: 47 });
  });

  test("each hospital in the live run has a status in words, never a score", () => {
    const s = base([inRun("a", 186), inRun("b", 186, "paused"), node("c", "down")], running(),
      { metrics: { a: [{ round: 186, loss: 0.41, accuracy: 0.83 }] } });
    const out = liveHospitals(s);
    assert.deepEqual(out.map((h) => [h.display_name, h.label, h.tone]), [
      ["Harbour General", "Training", "active"],
      ["St Mary's", "Paused", "waiting"],
      ["Northfield Clinic", "Offline since 09:00 (3 h ago)", "attention"],
    ]);
    assert.ok(!JSON.stringify(out).match(/0\.41|0\.83|loss|accuracy/));
  });

  test("a hospital the run waits for is Not answering; the others wait with it", () => {
    const run = running({ waiting: { for: ["b"], names: { b: "St Mary's" }, round: 186, since: at(10, 41) } });
    assert.deepEqual(hospitalRunStatus(inRun("a", 186), run), { tone: "waiting", label: "Waiting with the others" });
    assert.equal(hospitalRunStatus(node("b", "down"), run, NOON.getTime()).label, "Not answering · Offline since 09:00");
  });

  test("the waiting notice says for whom, since when, that nothing is lost, and when it gives up (B4)", () => {
    const run = running({ waiting: { for: ["b"], names: { b: "St Mary's" }, round: 186, since: at(10, 41),
      gives_up_at: at(12, 41), wait_limit_s: 7200 } });
    const w = waitingNotice(run);
    assert.equal(w.title, "Run run-13 is waiting for St Mary's");
    assert.equal(w.body, "Paused at round 186 since 10:41. Nothing is lost: it continues by itself when it is back. "
      + "It waits up to 2 h in total, until 12:41, and then ends without an agreed model; every hospital keeps its "
      + "data and progress. To go on without it, remove it from the network; or stop the run.");
    assert.deepEqual(w.members, [{ node_id: "b", display_name: "St Mary's" }]);
    assert.equal(waitingNotice(running()), null);
    assert.equal(waitingNotice({ ...run, state: "stopped" }), null, "a run that is over waits for nobody");
  });

  test("agreement is explained in plain words, and an engine without a check says so", () => {
    assert.match(agreementText({ run: { engine: "naive gossip baseline" }, consensus: { edges: [] } }).text,
      /does not measure agreement/);
    const c = { edges: ["a|b"], latest_round: 40, reached: false, series: [] };
    assert.match(agreementText({ consensus: c }).text, /^Not agreed yet: .* 3 rounds in a row\.$/);
  });

  test("a run that ended at the wait limit names who did not come back, and what to try", () => {
    const s = base(chain.map((id) => node(id, "alive")), running({ state: "ended_without_consensus" }));
    const entry = { result: "no-agreement", ended_round: 186,
      reason: { kind: "wait-limit", waiting_for: [{ node_id: "b", display_name: "St Mary's" }], wait_limit_s: 7200 } };
    const out = finishedRun(s, entry);
    assert.equal(out.title, "Run run-13 ended: St Mary's didn't come back within 2 h");
    assert.match(out.body, /^The run waited at round 186 and then ended without an agreed model\. Every hospital keeps its data/);
    assert.match(out.next, /Start again once St Mary's is online/);
  });

  test("a round-limit end, a stop while waiting, a removed member and a forced start are each said plainly", () => {
    const ended = base([], running({ state: "ended_without_consensus" }));
    assert.match(finishedRun(ended, { result: "no-agreement", reason: { kind: "round-limit" } }).body,
      /^It used all 400 rounds and the hospitals still hold different models/);
    const stopped = base([], running({ state: "stopped" }));
    const s = finishedRun(stopped, { result: "stopped", ended_round: 190,
      reason: { kind: "stopped", while_waiting_for: [{ node_id: "b", display_name: "St Mary's" }] } });
    assert.equal(s.title, "Run run-13 was stopped at round 190");
    assert.match(s.body, /^It was stopped while it waited for St Mary's before the hospitals agreed/);
    const done = base([], running({ state: "completed" }));
    const agreed = finishedRun(done, { result: "agreed", converged_round: 212,
      removed: [{ node_id: "b", display_name: "St Mary's" }],
      forced: { by: "arao", at: new Date(2026, 11, 17, 9, 2).toISOString(), past: [{ node_id: "c", display_name: "Northfield Clinic" }] } });
    assert.equal(agreed.title, "Run run-13 agreed at round 212");
    assert.match(agreed.body, /It was started without Northfield Clinic by arao at 09:02\. It went on without St Mary's after you removed it\./);
    assert.equal(finishedRun(base([], running())), null, "a live run is not finished");
  });

  test("after every hospital restarts, the snapshot's stalled run reads as the end the hospitals recorded", () => {
    const stalled = base(chain.map((id) => node(id, "alive")), running({ state: "stalled" }));
    const agreed = finishedRun(stalled, { result: "agreed", converged_round: 250 });
    assert.equal(agreed.title, "Run run-13 agreed at round 250");
    assert.equal(agreed.tone, "ok");
    assert.equal(finishedRun(stalled, { result: "stopped", ended_round: 40 }).title, "Run run-13 was stopped at round 40");
    assert.match(finishedRun(stalled, { result: "no-agreement", reason: { kind: "round-limit" } }).title, /ended without agreement/);
    // only a run with no recorded end stopped making progress
    assert.equal(finishedRun(stalled, { result: "unfinished" }).title, "Run run-13 stopped making progress");
    assert.equal(finishedRun(stalled).title, "Run run-13 stopped making progress");
  });

  test("history tags: how the run ended first, then a forced start and a removed member", () => {
    const tags = historyTags({ result: "no-agreement", total_rounds: 400, reason: { kind: "wait-limit" },
      forced: { past: [{ node_id: "b", display_name: "St Mary's" }] }, removed: [{ node_id: "c", display_name: "Northfield Clinic" }] });
    assert.deepEqual(tags.map((t) => t.text), ["Ended without agreement", "Waited too long", "Started without St Mary's",
      "Went on without Northfield Clinic (removed)"]);
    assert.deepEqual(historyTags({ result: "agreed", converged_round: 212 }).map((t) => t.text), ["Agreed at round 212"]);
    assert.deepEqual(historyTags({ result: "unfinished" }, "running").map((t) => t.text), ["In progress"]);
  });

  test("Start anyway goes without the hospitals not online, or the ones the server's refusal named", () => {
    assert.deepEqual(startAnywayWithout(oneOffline()).map((n) => [n.display_name, n.status]),
      [["St Mary's", "Offline since 09:00 (3 h ago)"]]);
    assert.deepEqual(startAnywayWithout(allOnline(), [{ node_id: "b", display_name: "St Mary's" }]),
      [{ node_id: "b", display_name: "St Mary's", status: null }]);
  });
});

let server;
let Runs;
let StartDialog;

before(async () => {
  server = await createServer({
    configFile: new URL("../vite.config.js", import.meta.url).pathname,
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  Runs = (await server.ssrLoadModule("/src/pages/Runs.jsx")).default;
  StartDialog = (await server.ssrLoadModule("/src/components/StartDialog.jsx")).default;
});

after(() => server?.close());

const page = (snapshot, connection = "live") => renderToStaticMarkup(createElement(Runs, { snapshot, connection,
  onStart: () => {} }));
const section = (markup, testid) => {
  const m = markup.match(new RegExp(`<(\\w+)[^>]*data-testid="${testid}"[^>]*>`));
  if (!m) return null;
  const start = m.index;
  // the element's own markup up to its matching close tag
  let depth = 0;
  const re = new RegExp(`<(/?)${m[1]}\\b[^>]*>`, "g");
  re.lastIndex = start;
  for (let t = re.exec(markup); t; t = re.exec(markup)) {
    depth += t[1] ? -1 : 1;
    if (depth === 0) return markup.slice(start, re.lastIndex);
  }
  return markup.slice(start);
};
const buttons = (markup) => [...markup.matchAll(/<(button|a)\b([^>]*)>(.*?)<\/\1>/gs)].map((m) => ({
  text: text(m[3]), cls: (m[2].match(/class="([^"]*)"/) || [])[1] || "", disabled: /aria-disabled="true"/.test(m[2]),
  testid: (m[2].match(/data-testid="([^"]*)"/) || [])[1] }));

describe("the Runs page", () => {
  test("with every hospital online, Start run is the card's enabled primary action", () => {
    const card = section(page(allOnline()), "next-run");
    assert.match(card, /data-state="ready"/);
    const start = buttons(card).find((b) => b.testid === "start-run");
    assert.equal(start.text, "Start run");
    assert.match(start.cls, /ui-btn--primary/);
    assert.equal(start.disabled, false);
    assert.match(text(card), /Hospitals online 3 of 3/);
  });

  test("with a hospital offline, Start is disabled with R3's plain reason beside it, then Remove or Start anyway", () => {
    const card = section(page(oneOffline()), "next-run");
    assert.match(card, /data-state="offline"/);
    assert.match(text(section(card, "start-reason")), /^St Mary's has been offline since 09:00 \(3 h ago\)\. A run started now would wait for it at every round and end without an agreed model\./);
    const b = buttons(card);
    const start = b.find((x) => x.testid === "start-run");
    assert.equal(start.disabled, true);
    assert.match(card, /aria-describedby="next-run-reason"/);
    assert.equal(b.find((x) => x.testid === "start-remove").text, "Remove on Network...");
    const force = b.find((x) => x.testid === "start-run-force");
    assert.equal(force.text, "Start anyway...");
    assert.doesNotMatch(force.cls, /ui-btn--primary/, "Start anyway is never the primary button");
  });

  test("with no hospitals, the page says so and offers an invite instead of a Start that can only fail", () => {
    const out = page({ ...base([]), topology: { chain: [], links: [], left: [], epoch: null } });
    assert.match(text(section(out, "next-run")), /No hospitals yet .* Invite a hospital/);
    assert.ok(!buttons(out).some((b) => b.testid === "start-run"));
  });

  test("before the hub answers it says it is connecting, with no runs or numbers made up", () => {
    const out = text(page(null, "connecting"));
    assert.match(out, /Connecting to your hub/);
    assert.doesNotMatch(out, /run-\d|Round \d/);
  });

  test("a live run shows round, agreement and each hospital's status only, with Pause and Stop", () => {
    const s = base([inRun("a", 186), inRun("b", 186), inRun("c", 186)], running(),
      { metrics: { a: [{ round: 186, loss: 0.4123, accuracy: 0.8312 }] } });
    const out = page(s);
    const live = section(out, "live-run");
    assert.match(text(live), /Run run-13 Round 186 of up to 400\./);
    assert.match(text(section(live, "live-hospitals")), /Harbour General Training St Mary's Training Northfield Clinic Training/);
    assert.match(text(live), /Sent this round: 6\.0 KB/);
    assert.match(text(live), /This view shows each hospital's status only/);
    assert.deepEqual(buttons(live).map((b) => b.text), ["Pause", "Stop"]);
    assert.doesNotMatch(out, /0\.41|0\.83|41%|83%|Accuracy|Validation loss/i, "no hospital's scores mid-run");
    assert.equal(section(out, "next-run"), null, "no Start while a run is on");
  });

  test("a waiting run's card carries Remove-and-continue and Stop (B4)", () => {
    const s = base([inRun("a", 186), node("b", "down"), inRun("c", 186)], running({ waiting: { for: ["b"],
      names: { b: "St Mary's" }, round: 186, since: at(10, 41), gives_up_at: at(12, 41), wait_limit_s: 7200 } }));
    const card = section(page(s), "run-waiting");
    assert.match(text(card), /Run run-13 is waiting for St Mary's/);
    assert.deepEqual(buttons(card).map((b) => [b.testid, b.text]), [
      ["waiting-remove", "Remove St Mary's and continue..."], ["waiting-stop", "Stop run"]]);
  });

  test("a run that ended without agreement says why before the next Start", () => {
    const s = base(chain.map((id) => node(id, "alive")), running({ state: "ended_without_consensus" }));
    const out = page(s);
    assert.match(text(section(out, "finished-run")), /Run run-13 ended without agreement It used all 400 rounds/);
    assert.ok(out.indexOf('data-testid="finished-run"') < out.indexOf('data-testid="next-run"'));
  });

  test("a stalled run shows no verdict until the history has said how it ended", () => {
    const s = base(chain.map((id) => node(id, "alive")), running({ state: "stalled" }));
    assert.equal(section(page(s), "finished-run"), null);
  });

  test("the history loads from /api/runs: a placeholder until it answers", () => {
    assert.match(section(page(allOnline()), "run-history"), /Loading the run history/);
  });
});

describe("the Start dialog", () => {
  const dialog = (snapshot) => renderToStaticMarkup(createElement(StartDialog, { open: true, snapshot,
    connection: "live", onClose: () => {} }));

  test("with everyone online it confirms what will run, and Start run is the primary action", () => {
    const out = dialog(allOnline());
    assert.match(out, /data-mode="start"/);
    assert.match(text(out), /Start a training run Model Q-GADMM b=2 .* Hospitals 3 online: Harbour General, St Mary's and Northfield Clinic Round limit/);
    const b = buttons(out);
    assert.deepEqual(b.map((x) => x.text), ["Cancel", "Start run"]);
    assert.match(b[1].cls, /ui-btn--primary/);
    assert.doesNotMatch(text(out), /Start anyway|config\/\*\.yaml/);
  });

  test("Start anyway asks for an explicit acknowledgement and is never the primary button", () => {
    const out = dialog(oneOffline());
    assert.match(out, /data-mode="anyway"/);
    assert.match(out, /role="alertdialog"/);
    assert.match(text(out), /^Start without St Mary's\? St Mary's: Offline since 09:00 \(3 h ago\)/);
    assert.match(out, /<input type="checkbox"[^>]*data-testid="start-understand"/);
    assert.doesNotMatch(out.match(/<input type="checkbox"[^>]*>/)[0], /checked/, "the box starts unticked");
    assert.match(text(out), /I understand the run will most likely end without agreement, and that St Mary's will not take part\./);
    assert.match(text(out), /recorded in the activity log with your name, the time, and which hospital was not online/);
    const force = buttons(out).find((b) => b.testid === "start-force");
    assert.equal(force.text, "Start anyway");
    assert.match(force.cls, /ui-btn--secondary/);
    assert.equal(force.disabled, true, "disabled until the box is ticked");
    assert.ok(!buttons(out).some((b) => /ui-btn--primary/.test(b.cls)));
  });
});
