// The UI's static files, shared by the hub's server (server/index.js) and the demo hub (server/demo-hub.js):
// every path that is not a file of the build answers with index.html, so the UI's path routes load on a reload.

import fs from "node:fs";
import path from "node:path";

const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".css": "text/css",
  ".svg": "image/svg+xml",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
  ".json": "application/json",
};

export function send(res, status, body, type = "application/json", headers = {}) {
  res.writeHead(status, { "Content-Type": type, "Cache-Control": "no-store", ...headers });
  res.end(typeof body === "string" || Buffer.isBuffer(body) ? body : JSON.stringify(body));
}

export function parseUrl(req) {
  try {
    return new URL(`http://x${req.url}`);
  } catch {
    return null;
  }
}

// `page`, when given, rewrites index.html's text before it is sent (the demo hub marks its page with it).
export function serveStatic(dist, req, res, { page = null } = {}) {
  const url = parseUrl(req);
  if (!url) return send(res, 400, { detail: "bad request" });
  let pathname;
  try {
    pathname = decodeURIComponent(url.pathname);
  } catch {
    return send(res, 400, { detail: "bad request" });
  }
  let file = path.resolve(dist, `.${path.sep}${pathname}`);
  // inside dist itself: a sibling folder whose name merely starts with dist's (dist-secret/) is outside it
  const root = path.resolve(dist);
  if (file !== root && !file.startsWith(root + path.sep)) return send(res, 403, { detail: "forbidden" });
  if (!fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(dist, "index.html");
  if (!fs.existsSync(file)) return send(res, 404, { detail: "dashboard not built" });
  const type = TYPES[path.extname(file)] || "application/octet-stream";
  const html = file.endsWith("index.html");
  if (html && page) return send(res, 200, page(fs.readFileSync(file, "utf8")), type);
  res.writeHead(200, { "Content-Type": type, "Cache-Control": html ? "no-store" : "public, max-age=3600" });
  fs.createReadStream(file).pipe(res);
}
