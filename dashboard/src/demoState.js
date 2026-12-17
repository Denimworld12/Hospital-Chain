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
