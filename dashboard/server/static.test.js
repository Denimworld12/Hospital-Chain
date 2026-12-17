// node --test: the UI's static files (server/static.js), served by the hub and the demo hub.

import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { serveStatic } from "./static.js";

let lab;
let server;
let port;

before(async () => {
  lab = fs.mkdtempSync(path.join(os.tmpdir(), "medchain-static-"));
  const dist = path.join(lab, "dist");
  fs.mkdirSync(path.join(dist, "assets"), { recursive: true });
  fs.writeFileSync(path.join(dist, "index.html"), "index");
  fs.writeFileSync(path.join(dist, "assets", "app.js"), "app");
  fs.mkdirSync(path.join(lab, "dist-secret"));
  fs.writeFileSync(path.join(lab, "dist-secret", "s.txt"), "secret");
  fs.writeFileSync(path.join(lab, "outside.txt"), "outside");
  server = http.createServer((req, res) => serveStatic(dist, req, res));
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  port = server.address().port;
});

after(() => {
  server?.close();
  fs.rmSync(lab, { recursive: true, force: true });
});

// a raw HTTP/1.0 request line (no chunking), so the client does not normalise the path first
const get = (target) => new Promise((resolve) => {
  const c = net.connect(port, "127.0.0.1", () => c.write(`GET ${target} HTTP/1.0\r\nHost: x\r\n\r\n`));
  let out = "";
  c.on("data", (d) => (out += d));
  c.on("close", () => resolve({ status: Number(out.split(" ")[1]), body: out.split("\r\n\r\n").slice(1).join("") }));
});

test("files of the build are served, and any other path is the UI's index.html", async () => {
  assert.deepEqual(await get("/assets/app.js"), { status: 200, body: "app" });
  assert.deepEqual(await get("/demo/nodes"), { status: 200, body: "index" });
});

test("nothing outside the build is served, not even a sibling folder whose name starts like it", async () => {
  for (const target of ["/..%2Fdist-secret%2Fs.txt", "/..%2Foutside.txt", "/../dist-secret/s.txt", "/%2e%2e/outside.txt"]) {
    const { status, body } = await get(target);
    assert.ok(!["secret", "outside"].includes(body), `${target} -> ${status} ${body}`);
  }
  assert.equal((await get("/..%2Fdist-secret%2Fs.txt")).status, 403);
});
