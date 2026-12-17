// node --test: what a hospital's node receives from the dashboard (server/control.js). Its operator can log every
// header, so it must be that node's own control token: never the hub's admin token, never another node's token.

import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { callNode, controlKey, nodeToken } from "./control.js";

// the same vector as tests/unit/test_control.py: node/control.py must derive the same tokens
test("tokens match the directory's derivation", () => {
  assert.equal(nodeToken("test-node-control-key", "hospital-a"), "SMTAa760yYOX2PxECodDo5RzOzCkQpIymh7eRt7GTSE");
});

async function headerLoggingNode() {
  const seen = [];
  const server = http.createServer((req, res) => {
    seen.push({ path: req.url, headers: req.headers });
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end("{}");
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  return { seen, server, url: `http://127.0.0.1:${server.address().port}` };
}

test("a hospital's node never receives the hub's admin token, only its own control token", async () => {
  const hub = fs.mkdtempSync(path.join(os.tmpdir(), "hub-"));
  const admin = "the-hubs-admin-token";
  fs.writeFileSync(path.join(hub, "admin_token"), admin + "\n");
  fs.writeFileSync(path.join(hub, "node_control_key"), "the-hubs-node-control-key\n");
  const key = controlKey(path.join(hub, "node_control_key"));
  const evil = await headerLoggingNode();
  try {
    const node = { node_id: "evil-hospital", url: evil.url };
    await callNode(node, "/model", {}, key);
    await callNode(node, "/round/stop", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }, key);
    await callNode(node, "/assess", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }, key);
    assert.equal(evil.seen.length, 3);
    for (const { headers } of evil.seen) {
      const sent = Object.values(headers).join("\n");
      assert.ok(!sent.includes(admin), "the hub's admin token reached a hospital's node");
      assert.equal(headers["x-medchain-admin"], nodeToken(key, "evil-hospital"));
      assert.notEqual(headers["x-medchain-admin"], nodeToken(key, "hospital-b")); // opens no other node
    }
  } finally {
    evil.server.close();
    fs.rmSync(hub, { recursive: true, force: true });
  }
});

test("no control key, no credential", async () => {
  const evil = await headerLoggingNode();
  try {
    await callNode({ node_id: "a", url: evil.url }, "/model", {}, controlKey("/nonexistent/node_control_key"));
    assert.equal(evil.seen[0].headers["x-medchain-admin"], undefined);
  } finally {
    evil.server.close();
  }
});
