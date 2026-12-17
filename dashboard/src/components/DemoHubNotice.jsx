import PublicPage from "./PublicPage.jsx";
import { Link } from "../router.js";
import { DEMO } from "../routes.js";
import { SET_UP_A_HUB } from "../hub.js";

// What /signin and /app show on the public demo hub (server/demo-hub.js): it has no accounts, so there is nothing to
// sign in to. It says so, instead of dropping the visitor into the demo with no word, and offers the two ways on:
// watch the demo, or set up a hub of their own. Static like every public page: no session, no API call.
export default function DemoHubNotice({ path = "/signin" }) {
  return (
    <PublicPage path={path} testId="demo-hub-notice" demoHub>
      <section className="section">
        <div className="page demo-hub-notice">
          <h1 className="heading">This is MedChain&apos;s public demo</h1>
          <p>
            It has no accounts and controls nothing, so there is nothing to sign in to here. Watch the demo: a recorded
            training run, played on a loop. To run a network of your own, set up your own hub and sign in there.
          </p>
          <div className="hero__actions">
            <Link className="pill pill--primary" to={DEMO} data-action="demo">Watch the demo</Link>
            <a className="pill pill--secondary" href={SET_UP_A_HUB} data-action="own-hub">Set up your own hub</a>
          </div>
        </div>
      </section>
    </PublicPage>
  );
}
