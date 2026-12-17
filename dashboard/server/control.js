// What the dashboard sends a hospital's node (/round/*, /assess*, GET /model): that node's own control token
// in X-MedChain-Admin, never the hub's admin token. A node's operator can log every header it receives, so the
// admin token (the directory's credential: join codes, removing hospitals) must never travel there.
//
// Each node's token is HMAC-SHA256 of its node id under the hub's node control key, a file the directory makes on
// first start beside the admin token (node/control.py derives the same tokens, and tells each node only its own
// token's SHA-256). The token one hospital sees opens its own node and nothing else.

import crypto from "node:crypto";
import fs from "node:fs";

const KEY_FILE = process.env.NODE_CONTROL_KEY_FILE || "/hub/node_control_key";
const CONTEXT = "medchain-node-control-v1:";

export function controlKey(file = KEY_FILE) {
  try {
    return fs.readFileSync(file, "utf8").trim();
  } catch {
    return "";
  }
}

export function nodeToken(key, nodeId) {
  return crypto.createHmac("sha256", key).update(CONTEXT + nodeId).digest("base64url");
}

// fetch() one of `node`'s endpoints ({ node_id, url }) with its control token; no key, no credential (the node
// answers 401, which the caller reports)
export function callNode(node, path, init = {}, key = controlKey()) {
  const headers = { ...(init.headers || {}), ...(key ? { "X-MedChain-Admin": nodeToken(key, node.node_id) } : {}) };
  return fetch(`${node.url}${path}`, { ...init, headers });
}
