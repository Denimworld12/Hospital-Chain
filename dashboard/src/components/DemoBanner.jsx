import { Link } from "../router.js";
import { LANDING } from "../routes.js";

// "1:05" for 65 seconds.
export const clock = (seconds) => {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

// The read-only demo's banner (/demo): says plainly that what follows is a recording on a loop, shows how far
// this pass has played (`loop`: the demo hub's snapshot.demo), and leads back to what MedChain is. (No sign-in:
// a demo hub has no accounts, and an organiser signs in on their own hub.)
export default function DemoBanner({ loop, connection }) {
  return (
    <div className="demo-banner" role="region" aria-label="Demo" data-testid="demo-banner">
      <div className="page demo-banner__inner">
        <p className="demo-banner__text">
          <strong>Demo: recorded, nothing is live.</strong>{" "}
          {connection === "unavailable"
            ? "This hub runs a real network and has no demo: the demo runs on a MedChain demo hub."
            : loop?.ended
              ? "The run is over: the hospitals agreed on one model. It starts again in a moment. An organiser watches their own network on their own hub."
              : "A real training run on public data, on a loop: three hospitals train, a fourth joins, they agree on one model."}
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
