import { PUBLIC_DEMO_URL } from "../landing.js";
import { Link } from "../router.js";
import { LANDING } from "../routes.js";

// "1:05" for 65 seconds.
export const clock = (seconds) => {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

// What the banner says, by the stream's state (src/demoState.js) and the loop's position.
function bannerText(connection, loop) {
  if (connection === "unsupported") return "This browser cannot show the demo: it is too old to unpack the demo's data. Please update it.";
  if (connection === "busy") return "The demo hub is full right now, or has all the viewers it takes from your network. Trying again...";
  if (!loop) return "Connecting to the demo hub...";
  if (connection === "reconnecting") return "Lost the demo stream. Reconnecting...";
  if (loop.ended) {
    return "The run is over: the hospitals agreed on one model. It starts again in a moment. "
      + "An organiser watches their own network on their own hub.";
  }
  return "A real training run on public data, on a loop: three hospitals train, a fourth joins, they agree on one model.";
}

// The read-only demo's banner (/demo): says plainly that what follows is a recording on a loop, shows how far
// this pass has played (`loop`: the demo hub's snapshot.demo), and leads back to what MedChain is. (No sign-in:
// a demo hub has no accounts, and an organiser signs in on their own hub.)
// On a hub that runs a real network (connection "unavailable": it said it is no demo hub) the page is no demo at
// all: one honest sentence and the way to the hosted public demo.
export default function DemoBanner({ loop, connection }) {
  if (connection === "unavailable") {
    return (
      <div className="demo-banner" role="region" aria-label="Demo" data-testid="demo-banner">
        <div className="page demo-banner__inner">
          <p className="demo-banner__text">
            <strong>This is a MedChain network&apos;s own hub, not the demo.</strong>{" "}
            Watch the public demo at <a href={PUBLIC_DEMO_URL} data-testid="public-demo-link">{PUBLIC_DEMO_URL}</a>.
          </p>
          <div className="demo-banner__actions">
            <Link className="pill pill--secondary" to={LANDING}>About MedChain</Link>
          </div>
        </div>
      </div>
    );
  }
  return (
    <div className="demo-banner" role="region" aria-label="Demo" data-testid="demo-banner">
      <div className="page demo-banner__inner">
        <p className="demo-banner__text">
          <strong>Demo: recorded, nothing is live.</strong>{" "}
          {bannerText(connection, loop)}
        </p>
        <div className="demo-banner__actions">
          {loop?.duration > 0 && (
            <span className="demo-banner__clock" data-testid="demo-clock">
              {clock(loop.t)} / {clock(loop.duration)}
            </span>
          )}
          <Link className={`pill pill--${loop?.ended ? "primary" : "secondary"}`} to={LANDING}>About MedChain</Link>
        </div>
      </div>
    </div>
  );
}
