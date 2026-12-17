// What the demo page says when the demo stream (/demo/ws) is closed or refused. Pure, so node --test covers it.
//
// Only a demo hub serves the stream, and both kinds of hub answer GET /api/auth/me without a session; a demo hub's
// answer carries demo_hub: true. So a refused stream means:
//   "unavailable"   this hub said it is not a demo hub: it has no demo (and the page stops asking);
//   "busy"          a demo hub refused it before it ever opened: full (or too many viewers from this address);
//   "reconnecting"  the stream was open and dropped, or the hub could not be asked: try again.
export function demoConnection(me, { opened }) {
  if (!me) return "reconnecting";
  if (me.demo_hub !== true) return "unavailable";
  return opened ? "reconnecting" : "busy";
}

// The hub's answer to GET /api/auth/me, or null when it did not answer as itself: an error status (a proxy's or a
// CDN's 429 or 502, even with a JSON body) says nothing about what the hub is, so the page tries again.
export async function hubAnswer(res) {
  return res.ok ? res.json() : null;
}

// Whether this browser can unzip the demo stream's snapshots (DecompressionStream: every browser since 2023).
export const canDecode = (scope = globalThis) => typeof scope.DecompressionStream === "function";

// A message on the demo stream: small ones are JSON text, large ones (snapshots) gzipped JSON in a binary frame
// (server/demo-hub.js gzips each once for every viewer).
export async function decodeFrame(data) {
  if (typeof data === "string") return JSON.parse(data);
  const text = await new Response(new Blob([data]).stream().pipeThrough(new DecompressionStream("gzip"))).text();
  return JSON.parse(text);
}
